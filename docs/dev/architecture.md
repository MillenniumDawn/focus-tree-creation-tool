# Architecture

## Package map

`src/hoi4cm/`, one bullet per subpackage:

- **`core/`**: logging, config, paths, i18n, the Pillow import gate
  (`image.py`, so a missing optional extra degrades to placeholders), a block
  copy for uncompressed DDS files (`dds.py`, registered with Pillow by `image.py`),
  path/XML sanitizing, the sparse undo stack (`undo.py`, `UndoStack`; a
  keyed `run` folds a stream of edits such as keystrokes in one effect field
  into one entry, and `record` pushes only if the edit changed something),
  a bounded LRU mapping (`lru.py`, `LRUCache`) backing the in-memory
  `PhotoImage` caches, and `desktop.py` (`open_external`), which opens URLs
  and folders and undoes the frozen Linux build's `LD_LIBRARY_PATH` change so
  the browser or file manager loads its own libraries. Re-exported flat through `core/__init__.py` (the
  "facade", see below). Everything else in the package can depend on `core`;
  `app_config.py` owns persisted preferences and builds immutable scan inputs;
  it uses the mod scan settings and localisation target types. Other core
  submodules outside the facade depend on nothing else in `hoi4cm`.
- **`data/`**: static tables: `EFFECT_DEFS`/`MODIFIER_DEFS`/`TRIGGER_DEFS`. No
  logic beyond lookup helpers. An effect or trigger names its fields and, where they
  aren't enough, has the `script` that the game reads (see the top of `effects.py`).
- **`models/`**: `Focus`, the plain-data class behind every canvas item,
  and `document.py` (`FocusDocument`/`TreeDocument`/`EditorWorkspace`, the
  revision-tracked document the canvas caches key off, see "Revision
  discipline"). `to_dict`/`from_dict` for JSON round-trips (autosave, tree
  files). `App.workspace` is the open project: the main tree, one
  `TreeDocument` per loaded shared or joint tree, and the focuses, which
  `App.focuses` returns. Read and change the project there and keep no second
  copy in an `App` attribute. The tree of a focus is its `tree_idx`, and
  `FocusDocument.ids_in_tree` returns the focuses of a tree. File paths are
  absolute while a mod is loaded;
  `encode_project` writes them relative to the mod and
  `resolve_project_paths` turns them back. A path that is still relative comes
  from a project whose mod isn't loaded, and an export does not write to it. When a
  mod with that file is loaded, `find_tree_files` (`ui/export_targets.py`) points the
  tree at it, also in the copies that undo brings back.
  `EditorWorkspace.signature()` covers every saved field besides the focuses,
  so a new field on one of the dataclasses counts as an unsaved change without
  further code. A focus can stand between two cells, so every sum of positions goes
  through `grid_number`. Older versions placed it at 0, 0: `TreeDocument.decimals_lost`
  marks a tree from their projects, and an export of it doesn't write that to the file.
  `baseline.py` holds what the script and the texts of a tree were
  when the app last read or wrote them (`Baseline`, compressed). It has the script of the
  file that the tree was read from and of the last ones it was exported to. The texts
  belong to a mod and a language instead, because copies of a tree in one mod share its
  localisation. The copies of a tree that undo keeps share the baseline, and a project
  saves it. An export changes nothing else, so it leaves the project unsaved but its
  validation current.
  `ui/tree_fields.py` ties the tree id and continuous focus
  position entries to the workspace. Snapshot a tree with
  `TreeDocument.copy()`, since `dataclasses.replace` shares its metadata and
  lists with the original. `sidebar_form.py` holds the pure sidebar-form
  snapshot helpers (`FocusSidebarValues`, `sidebar_values_match_focus`) the
  select-away autosave dirty check runs through.
- **`script/`**: low-level HOI4 script marshalling: `dict_to_raw`,
  `append_scripted_loc`. Pure string/dict work. `statements.py` writes an entry of
  the effect and trigger lists with the values of its fields. Both the pickers and
  the export of a focus's effects (`effects.py`) use it, so an entry has one form.
  `loc_lines.py` holds the one pattern that finds a localisation key, and
  `first_words`, a quick check for whether a file can define some keys at all.
- **`focus_tree/`**: the parse/build/export pipeline for focus-tree script
  text. Pure, no tkinter: `parse.py` tokenizes and parses, `build.py` turns
  a `ParsedFocusTree` into `Focus` objects, `export.py` renders focuses back
  to script text given a caller-supplied effect renderer, `loc.py` builds
  matching configured-language localisation text (`build_loc_yml`).
  `loc.py` also owns `LocTarget`, the explicit HOI4 language table used to
  resolve each header, directory, and filename suffix,
  `drawio.py` walks a draw.io mxGraph XML export into the same `Focus`
  shape (`parse_drawio_graph`, `drawio_to_focus_data`,
  `build_drawio_focuses`; `core/ascii_fold.py` spells accented letters in
  plain ASCII for the IDs), `batch_load.py` walks a file list into parsed
  trees (`batch_load_trees`, `make_cancel_handle`), `codec.py`/
  `operations.py` hold the tree-script codec and focus operations, and
  `export_plan.py` owns the plain-data export plans the Tk shells submit to
  a sequential worker. When a plan writes back to an existing file,
  `source_layout.py` puts only the changed statements into it (#587). What
  changed is the difference to the tree's `Baseline`, so an edit that someone
  else made to the file since then stays, and `loc.py` does the same for each
  text. Without a baseline, as for a project from an older version, the file on
  disk takes its place. The file with the edits is used only if it exports to the
  same tree again; otherwise the whole tree is written, or, when the file has
  changed, the difference of the two exports is put into it. A file with an unmatched
  brace or quote is not written to, because an export evens the braces out in the wrong
  place. `unmatched_brace_note` names the line at the import. The texts of a shared or
  joint tree go to the localisation file that has most of them, and so do those of the
  main tree when no file is known for the language (`ExportPlan.finds_loc_file`). Save
  All searches the localisation once for all trees.
  `validate.py` is the pure validator (#132):
  `validate_document` takes the focus map plus caller-supplied sprite and
  loc-key sets, no Tk and no `MOD` globals.
- **`mod/`**: `ModIndex` (`index.py`): walks a mod's directory
  tree once and indexes sprites, focus/event/idea/decision IDs, scripted
  effects, scripted triggers, on-action hooks, dyn-mod IDs, country tags, and
  MD money-system paths. MD mode is detected from the mod identity or
  money-system file, unless `md_mode_override` is configured. `scan_cache.py`
  is the SQLite per-file cache backing warm reloads, `workspace_cache.py`
  stores the graphics snapshot that warm load restats, and `gfx_writer.py`
  preserves and extends sprite declarations. `workspace_files.py` is the
  single writer every mod-file save goes through (see "Writing mod files"
  below). `discovery.py` shares direct script listings and image enumeration
  with the dialogs. Strict listings retain hidden entries and propagate errors;
  wizard glob searches retain platform matching and suppress directory errors.
  Recursive image walks and strict flat listings stay separate. The graphics
  catalog keeps its own cancellable inventory walk. `localisation.py` shares
  the spirit and dynamic-modifier browsers' raw title/description lookup,
  preserving discovery order and their existing versioned-key matching rather
  than substituting the focus localisation decoder. `LocFinder` finds the
  definition the game uses for some keys, and `find_loc_definitions` all of them.
  `definitions.py` finds the script files that define some IDs, so that no wizard
  defines one again.
  `focus_references.py`
  plans a focus rename across the mod's files (#590). `focus_tree/rename.py`
  decides, by the key or block an ID sits in, whether it names the focus or an
  idea, flag or event with the same ID. Its `LoadedRename` changes the loaded trees
  for everything that gives a focus another ID: the form, the Code tab, Bulk Rename
  and Rename Focus Everywhere (`ui/rename_everywhere.py`).
- **`wizards/`**: the `open_*_wizard(app)` entry points (decision,
  event, national spirit, dynamic modifier, additional income, character).
  `_layout.py` builds the scrolling form, preview pane and bottom action bar,
  and `_fields.py` the form's fields, tied to a record. The Decision Maker is a
  package, `decision/`, with one module per part of its window.
  `_saves.py` writes what the wizards save, and `_texts.py` its localisation.
  `_income.py` checks an additional income and finds its place in the money files.
  `_shared.py` holds cross-wizard state. `_pickers.py` is the window that inserts an
  effect, trigger or modifier into a field, also for the focus editor.
  `character_codec.py` keeps character-file assignments as ordered
  occurrences so duplicate roles/portraits and unknown fields survive edits.
  Each menu callback in `app.py` imports its wizard from the submodule, and
  the package `__init__` imports none, so a launch loads no wizard; keep it
  that way when adding a seventh. See `wizards.md`.
- **`ui/`**: Tk-facing code: the three mixins `App` is built from —
  `CanvasMixin` (`canvas.py`), `EffectsMixin` (`effects_panel.py`, the
  sidebar Effects tab, the effect browser popup and the per-effect
  parameter form, whose fields come from `entry_form.py`), and `ModLoadingMixin`
  (`mod_loading.py`). Their shared
  host-state requirements are recorded as `CanvasHost`, `EffectsHost`, and
  `ModLoadingHost` protocols in `app_contracts.py`, checked against `App`
  without adding runtime inheritance. `CanvasMixin` additionally binds
  `CanvasHost` as a type-check-time base (never at runtime — `Protocol`
  must stay out of `App`'s MRO, pinned by `tests/test_app_mixin_mro.py`).
  The canvas's own state is typed and initialized in one place,
  `CanvasMixin._init_canvas_state` (production via `_bind_canvas`, tests
  via `AppFake`); render paths read the `None`-optional handles (minimap)
  directly instead of probing for attribute presence. `sprite_images.py` owns the separate synchronous
  PhotoImage LRU. Also
  `gfx_browser.py` (the universal GFX picker, the drag-to-place GFX
  editor, and the sidebar's narrower focus-icon picker, see
  `monolith-migration.md` for why there are two GFX browsers instead of
  one; plus `open_folder_gfx_browser`, the folder-list picker behind the
  spirit, event and dynamic-modifier wizards' picture fields),
  `settings_dialog.py` (`open_settings`), `menubar.py`/`toolbar.py`
  (`build_menubar`/`build_toolbar_row2`, the one-shot builders behind
  `App`'s top bar), `dropdown.py` (`MenuController`: the header menus, hover
  switching, submenus and arrow keys), `shortcuts.py` (the keyboard shortcut table, see
  "Keyboard shortcuts" below), `editor_chrome.py` (content navigation and save/validation
  status), `project_sidebar.py` (resizable/collapsible content navigation and
  native project Treeview), `project_index.py` (read-only ownership snapshots,
  ancestor-preserving name/ID/path filtering and resource discovery), `focus_editor.py` (the persistent contextual focus editor and tree
  settings), `focus_code.py` (the script of one focus, in a window and in the Code tab),
  `focus_actions.py` (captured-target canvas actions),
  `tutorial.py` (the first-launch teaching controller
  and widget highlights; it drives preview-only dropdowns through
  `dropdown.MenuController`), `tasks.py` (the `run_bg`/`progress_modal`
  background-worker plumbing, see "Threading model" below), the color themes
  (`theme.py` roles and presets, `theming.py` live recolor; see "Color themes"
  below), live language switching (`retranslate.py`), and small shared widgets (`Tooltip`, `_safe_after`,
  `UnderlinedTabButton` and `Debouncer`, which keeps one pending call per
  burst for the GFX browser searches).
  The virtualized pooled-row lists live here too: `focus_list.py`'s
  `VirtualFocusList` over `_PooledList`, reused by `checklist.py`'s
  `VirtualChecklist` and `loaded_trees.py` (the Loaded Trees panel in
  Tree Settings), plus `thumbnail_grid.py`'s own pooled virtual grid and
  `block_list.py`'s `VirtualBlockList` for rows of different heights (the
  Decision and Event Maker lists and previews). Also
  `scene_index.py` (hit-testing/culling over the document revision),
  `image_broker.py` (bounded decoded-image caches, see `performance.md`'s
  cache inventory), `canvas_renderer.py` (the `FocusCanvasBundle` drawn
  per focus), `tree_badges.py` (per-tree badge table),
  `error_report.py`/`file_errors.py` (handled-error dialog + log entry,
  see "Writing mod files"), `startup_check.py` (the `--smoke-test`
  runtime probe the release builds run), and `splash.py`. One exception
  to "Tk-facing": `viewport.py`
  is pure, no-tkinter viewport-culling math (`visible_world_rect`,
  `focus_visible`, `edge_visible`) that `CanvasMixin` calls into, kept
  separate so it has real headless test coverage like `focus_tree/`,
  instead of joining the rest of `ui/`'s manual-only surface (see
  `testing.md`).
- **`editor/`**: project save/load and autosave plumbing, no tkinter:
  `extra_tree_undo.py` pairs shallow extra-tree registry snapshots with the
  App's bounded focus undo history without copying tree metadata for ordinary
  edits. A document-replacing import snapshots the main-tree metadata and
  export targets as well, so undo/redo restore what the import overwrote. What is
  typed in Tree Settings has a small snapshot of its own (`TreeFieldsState`). It
  tracks actual committed entries for coalesced pushes and conditional
  code-edit records, including partial edits that raise and bounded eviction,
  `project_codec.py` (`write_project`/`read_project`/`encode_project`/
  `decode_project`, plus project-file-path validation) and
  `workspace_autosave.py` (the `~/.hoi4cm/autosave/workspace.json` primary
  and sibling `.autosave.json` paths, and their clearing). `recovery.py` captures
  compact immutable UTF-8 recovery bytes and checks generation and durable
  eligibility, with no live workspace objects passed to workers.
- **`perf/`**: the deterministic profiling harness (`tracking.py`, stdlib
  only, no tkinter) that `scripts/track_perf.py` drives; see
  `performance.md` for the areas and how to read a report. The separate
  `recovery_callback.py` probe measures full recovery callbacks and Tk timer gaps
  under an isolated display; it is not part of the headless tracking harness.

## Contextual editing and status

`FocusActions` owns the transient focus action buttons, their keyboard/list
fallback, captured focus ID, and lifecycle cleanup. Its PNG icons live in
`ui/assets/`, which the generated PyInstaller spec bundles beside the module.
`FocusEditor` owns one reusable window containing the existing Properties,
Effects, Conditions, and Code form. Advanced settings reveal the less common
properties and the Conditions/Code tabs. Tree settings share that window and
contain the loaded-tree controls, tree ID, and continuous-focus position.
`flush_pending_editor` validates numeric and occupied-position drafts and applies
unlocked code before selection, close, save, export, or undo can replace the form.
Invalid drafts remain visible for correction. Escape, the editor's window button
and quitting the app instead ask whether to discard an invalid draft; save, export,
undo and selection changes keep refusing. Widget builders and population
still live in `App`; this changes their host, not their ownership.

A form with old values writes them back on the next flush, so whatever changes the
selected focus from elsewhere has to call `_populate`. The Code tab (`CodeTab`) and the
heading follow by themselves: each status refresh calls `FocusEditor.follow`, which
shows the script again when the content revision has moved. During an edit the script
stays as typed, and **Lock** merges the edits into what the focus has by then.
`test_the_form_has_what_the_tree_has_after_each_action` checks this for the usual
actions; add new ones there.

`EditorChrome` keeps content navigation separate from focus-canvas tools, shows
the active content/tree, and exposes Save Project, Validate, Export, search,
reveal, and grouped zoom controls. Other content types open their existing
wizards; returning to Focus Trees preserves open wizard drafts. The status
controller polls only the selected form and code draft. Its signature combines
document revisions, explicit committed-edit signals, copied tree metadata, and
observation of the selected focus's committed fields/effects. It does not
serialize the workspace or walk all focus IDs on a status refresh. Successful
save/load records the saved signature; validation records its dispatch-time
signature, so a late result cannot mark newer edits current. This UI observation
does not replace the document's geometry/index revision discipline below.

## Dataflow

```
file text
  -> focus_tree.parse.parse_focus_tree      (tokenize + parse into ParsedFocusTree)
  -> focus_tree.build.build_focuses         (ParsedFocusTree -> list[Focus])
  -> App.focuses                            (App owns the live list, keyed by tree)
  -> CanvasMixin draw                       (Focus -> canvas items, dirty-key redraw)
  -> focus_tree.export.export_focus_tree    (Focus -> script text, on save/export)
  -> loc export                             (id -> configured-language YML entries)
```

Imported prerequisite, mutex, and relative-position names remain on the focus
until their target is present. `BuildContext` reconciles these references when
a batch or a later extra-tree adoption adds targets. Project saves and sparse
undo snapshots carry this import metadata. Batch workers register a built tree only after the
cancellation check, then reconcile the accepted batch once against its complete
lookup. Single-tree workers use existing names for lookup but leave live focus
objects untouched; Tk-thread adoption reconciles the completed document and
calls `FocusDocument.touch()` so canvas and reverse-link indexes are rebuilt
together. It then fills the form again, because the selected focus can have moved.

The selected HOI4 localisation language is persisted as `loc_language` on
`App.app_config` (`core.app_config.AppConfig`). UI code snapshots that string
into export plans and pure wizard
generators; worker code does not read mutable global settings. Existing edit
targets remain explicit overrides, while automatic discovery recursively
filters `localisation/` for the configured language. New texts of a tree that has
none in the mod go to `<TAG>_focus_l_<lang>.yml`, or for a shared or joint tree to
`<its file>_l_<lang>.yml` (`ui/export_targets.py`). The first language in
`Baseline.read_texts()` is the one the tree was read in. When an export is for another one,
the texts in the mod are translations, so it only adds missing texts and writes the ones
edited in the app. The baseline then remembers those for that language, so that a later
export doesn't undo what a translator makes of them.

Focus exports use `focus_tree/identifiers.py` to preserve IDs unchanged across
script declarations, references and localisation keys. Unsafe IDs and duplicate
title/description keys raise `ValueError` before the export plan writes its atomic
group. IDs are never silently normalized: preserved raw script may refer to them.
Localisation hydration looks up the original key exactly.

Parsing and export are pure and tested without a display. Everything from
`App.focuses` onward touches Tk and is exercised manually (see
`testing.md`).

## Writing mod files

Every write that lands in a user's mod goes through one class:
`hoi4cm.mod.workspace_files.WorkspaceFiles`. Nothing outside it may call
`open(path, "w")` on a mod file, a project `.json`, or a localisation
`.yml` — the target is usually a **tracked file the user already has**, and a
truncate-in-place write destroys it if the process dies mid-write (issue #46).

- **`write_text(path, text, encoding=...)`** — temp file in the target's own
  directory, `flush` + `fsync`, then `os.replace`. Creates missing parents
  and preserves the target's existing mode.
- **`write_texts([(path, text, encoding), ...])`** — the same, for a *group*
  of files that must land together. Every temp file is staged and fsynced
  before the first swap, so an encoding error or a full disk aborts while all
  targets still hold their old contents; if a swap fails part-way anyway, the
  already-swapped targets are restored from snapshots taken just before the
  swap. This is what the focus-tree `.txt` + loc `.yml` pair uses, so an
  export is never half-applied.
- **`append_text(...)`** — a plain append (nothing to truncate), used by the
  loc/scripted-loc paths that only ever add entries.

`notifying_workspace_files(index, mod_root, on_written=None)` (same module,
re-exported from `hoi4cm.wizards._shared`) builds a writer that updates only
its loaded mod. UI callers pass `App.note_mod_file_written`, which updates
that index, evicts affected names from the App's image cache, and makes visible
canvas cards re-request their icons, all on Tk.
Writing elsewhere never touches live state.

Script scans retain per-file contributions on the owning `ModIndex`. A successful
write or deletion reparses only that script file and rebuilds the affected domains'
ID lists, including focus variables. Duplicate contributors and scan ordering are
preserved. Domain lookup and contribution grouping resolve directory symlinks the
same way scans do, while rejecting targets outside the mod. Notifications refresh
every domain sharing a directory. Known file symlinks are retained with the scan
and checked on writes so their contributions refresh under their original names
(including event filename groups), without resolving every scanned file. The
notification invalidates that file's persistent contribution even when its size
and modification time did not change. Autocomplete reads these live lists when its
popup opens; it does not need a widget rebuild or full mod scan.

`mod.gfx_writer.append_sprite_types` renders declarations into new or existing
`spriteTypes` wrappers without replacing user content. Callers still pass the
result through `WorkspaceFiles`.

The other half of the contract is that a failure is **reported**, not
swallowed or raised as a traceback: `hoi4cm.ui.file_errors`'s
`report_write_failure(parent, path, error)` records it via `add_error()` (so
it reaches the in-app error log) and raises a dialog naming the file. The
monolith's `_export`, `_export_extra_tree` and `_save` all return `None`
through it rather than showing a success dialog for an export that never
landed.

`report_write_failure` delegates to the generic `hoi4cm.ui.error_report`'s
`report_error(msg, exc=None, *, parent=None, title=None)`, which is the one
place a handled error turns into a log entry (with the traceback when an
exception is given) plus a dialog. Synchronous import/parse/export failures
across the monolith and the wizards go through it (issue #52), so the
in-app error log sees what used to be dialog-only errors; background-task
failures were already covered by `run_bg` in `ui/tasks.py`.

One deliberate consequence: an atomic write needs write permission on the
target's **directory**, not just on the file. A read-only mod folder that used
to accept an in-place overwrite now fails with a clear dialog. That is the
intended trade — the alternative is truncating the user's tree and hoping.

## The core facade

`app.py` does not import individual `hoi4cm.core.foo` submodules. It
imports canonical names from `hoi4cm.core` itself:

```python
from hoi4cm.core import (
    CONFIG_PATH, EFFECT_DEFS, Focus, add_error, build_focuses,
    export_focus_tree, parse_focus_tree, sanitize_component, tr, ...
)
```

`core/__init__.py` re-exports from its own submodules (`config.py`,
`i18n.py`, `logger.py`, `paths.py`, `safe_path.py`, `safe_xml.py`) and also
re-exports from sibling subpackages (`data`, `focus_tree`, `models`, `script`)
so the monolith has one import line to maintain. UI helpers remain owned by
`hoi4cm.ui` and are not re-exported through core, keeping the core facade free
of Tk imports. When you extract a new module, add the public name to the owning
subpackage's `__all__`, then add it to `core/__init__.py`'s import and `__all__`
if the monolith (or a wizard) needs it from there.

The old underscore-aliasing story (`_cfg_load = cfg_load`, etc.) is gone
from the monolith. One survivor remains, but it moved with its only caller:
`_default_hoi4_mod_dir = default_hoi4_mod_dir` now lives in
`hoi4cm/ui/mod_loading.py`, kept because `_load_mod` (same module) still
references the underscore name. `settings_dialog.py`'s `open_settings`
calls `default_hoi4_mod_dir()` directly and never needed the alias.

## Mod ownership

Each App owns three separate objects, with no process-wide `MOD` facade:

- `index`: a Tk-free `ModIndex` containing scan results and the graphics catalog.
- `app_config`: an `AppConfig` holding saved preferences, including scan paths,
  localisation language, MD override, geometry, and recent mods. The config
  path remains `~/.hoi4_focus_maker.json`; unknown keys survive saves.
- `images`: a `SpriteImageCache` holding the 512-entry synchronous PhotoImage
  LRU and image errors. It does not hold the index. `ImageBroker` still owns
  the canvas and thumbnail pipeline; these caches have different keys and uses.

The `edit_*` targets are session fields on App, not scan results or saved
preferences. Wizards and GFX browsers receive the owning index and config
explicitly. Workers receive a candidate index and frozen `ScanSettings`, not
live settings or an image cache.

## Module-level singletons

A handful of modules hold process-lifetime state instead of being
instantiated per use. Know these before writing a test that touches them,
or state leaks across tests:

- **i18n state** (`hoi4cm.core.i18n`): `I18N_LANG`/`I18N_STRINGS` are
  module globals, loaded once at import time and reassigned by
  `set_language()`. Read them through `get_language()`/`tr()`, not by
  importing the globals directly (an imported name goes stale after a
  language switch). `I18N_LANGS` is built once at import from the
  `locales/*.json` files (see "UI translations" in `testing.md`), so adding a
  language needs no code change.
- **Logger state** (`hoi4cm.core.logger`): the error buffer, the
  registered error callback, and whether the excepthook is installed are
  all module globals. `test_logger.py`'s `log_state` fixture snapshots and
  restores all three around each test.
- **Focus IDs** (`hoi4cm.models.FocusDocument`): each document tracks its own
  allocation watermark and creates focuses through `new_focus()` or
  `allocate_id()`. `Focus` itself takes an explicit ID, so independent documents
  can safely reuse IDs. `Focus.from_dict` validates IDs without changing any
  allocator; `FocusDocument.load` rejects duplicate IDs before replacing its
  data, preserving existing focuses and references on failure. Allocation fails
  at `MAX_FOCUS_ID` without changing the watermark. `BuildContext` keeps an
  allocator across related `build_focuses()` calls, and batch imports pass one
  shared document allocator through all trees. UI workers seed that detached
  allocator with the live document's high-water mark, so undoing a focus does
  not make its id available to a later import.

## Revision discipline

`FocusDocument.revision` aliases `geometry_revision`, which invalidates focus
indexes and scene caches after geometry or topology changes. `SceneIndex`
(canvas hit-testing and culling) rebuilds when that revision moves, and the
minimap's world-bounds cache is keyed on `SceneIndex.revision`. The separate
`content_revision` tracks saveable focus edits. Normal document mutations bump
both revisions; sidebar edits that do not affect geometry or indexes call
`mark_content_changed()` instead. Dirty tracking and autosave deduplication use
`content_revision`, so a cost or description edit reaches recovery without
rebuilding scene or spatial indexes. Coordinate changes still go through
`FocusDocument.move()`, and fields that affect derived indexes use their
mutators or `touch()`. `structure_revision` advances with every change except a
pure `move()`, plus `mark_labels_changed()` for display labels such as the
localized name. Lists that show ids, names, labels and tree ownership (the project
explorer) key on it, so a drag or nudge does not rebuild them.

## Threading model (phase 5)

Mod scans, image loads, batch tree loading, and `.txt`/`.drawio` import
parsing use `ui/tasks.py`'s shared `run_bg` worker pool. A mod load snapshots
its settings into frozen `ScanSettings` and creates a separate `ModIndex`
on Tk, then scans that candidate off-thread. Only the Tk completion callback
adopts the candidate into `App.index`.

### Validation inputs

Prerequisite cycle detection uses an explicit depth-first traversal stack, so
deep chains do not depend on Python's recursion limit. Parent traversal and
cycle diagnostic ordering follow the existing depth-first order.

`ui/validation.py` owns the App's background validation scheduling. It compares
document identity and `content_revision`, catalog identity and generation, loaded
state, localisation path and file metadata, localisation language, and UI language
before copying anything. One worker owns a detached snapshot at a time. Edits
while it runs are coalesced into a latest-input follow-up; completion rechecks
those inputs before applying results. Unchanged redraws do not take snapshots or
read localisation again. Badge-result redraws use the visual channel only.

A one-second metadata poll catches external localisation changes and changes
without a redraw. It reads no file contents on Tk. The existing explicit Refresh
bypasses deduplication, coalescing repeated refreshes during a running pass. The
controller cancels its pending timer and poll when the App lifecycle closes.

### Recovery saves

`ui/recovery.py` owns the App's recovery scheduling and error streaks. It captures
one immutable UTF-8 snapshot on Tk, dispatches file work through `run_bg`, and
coalesces ticks during primary writes into one latest-state follow-up. The sibling
writer runs independently, retaining at most one running and one latest pending
snapshot, so a stalled sibling cannot starve primary saves. The successful primary
token holds detached metadata and document identity/revision, not another focus
snapshot. Completion does not change the manual-save dirty state.

`editor/recovery.py` stages each destination through `WorkspaceFiles.stage_bytes`.
No destination I/O runs under the generation lock, so a blocked sibling rename
cannot block primary writes or invalidation. Each destination retains one worker
across invalidation; its next generation waits for that worker to finish.

Recovery payloads carry an opaque eligibility token. `recovery_eligibility.py`
keeps one local SQLite row under `~/.hoi4cm/autosave/`, with the current token and
at most one previously committed token while a replacement is attempted. First
capture serialization completes before registration; failed capture or writing
leaves the previous recovery readable. Successful primary publication retires
the previous token. Repeated captures reuse the generation's token. Registry
transactions have a process-local lock independent of destination I/O, and zero
SQLite busy timeout for external contention.

Manual save, document replacement, declined restore, and clean shutdown revoke
eligibility before clearing or abandoning recovery. Even a rename already inside
the OS can therefore only leave an ineligible file after revocation. We do not
unlink that late output, which could race another process's newer publication.
`decode_project` and `read_project` reject revoked payloads, including manually
opened sibling files and reads after restart. Startup silently skips revoked
recovery. A crash preserves eligibility; a clean close intentionally discards
the current generation, including already completed recovery files. Ordinary
project files remain portable: decoding strips recovery metadata, and manual
saves do not inherit eligibility. Recovery eligibility is machine-local; copy an
ordinary saved project to transfer it. Loading a recovery decodes it before
revoking its generation and leaves it dirty with no ordinary save destination.
Startup restore also explicitly marks the recovered document dirty.
If revocation fails, normal close/save abort their state change
and report the failure; document replacement also fails before adoption.

Primary and sibling destinations share identical bytes, and partial failure
retries the complete pair. The asynchronous writer rejects tokenless payloads.
The existing bounded daemon executor lets process shutdown finish even if a
destination syscall never returns. See
[the callback measurements](perf-385-recovery.md) for the remaining snapshot pause
and memory cost.

### The `run_bg` contract

`run_bg(widget, work, on_done, on_error=None)` submits
`work` (a zero-arg callable) to a shared `ThreadPoolExecutor`
(`get_executor()`, lazily created, `max_workers=2`,
`thread_name_prefix="hoi4cm-bg"`). On success, `on_done(result)` runs on the
Tk thread via `_safe_after`. On any exception from `work`, it's logged
(`log.exception`) and recorded via `add_error` so it reaches the in-app
error log, then `on_error(exc)` runs on the Tk thread if given. Optional
`on_finally()` releases task UI once, before delivering the outcome, after
queued cancellation, or on completion of a stale task. This cleanup
uses the application lifetime, so replacing a document cannot suppress it;
application close or widget destruction still suppresses late callbacks.
Project loading uses this hook to release its progress-modal grab. Superseded
running work retains its grab until the worker finishes; `Future.cancel()`
cannot stop an already running parse.

The hard rule for anything inside `work`: **never touch Tk** (widgets,
`StringVar`/`BooleanVar`, canvas items, dialogs; Tkinter isn't
thread-safe), **never call `SpriteImageCache.get_image`** (`PhotoImage` construction is
Tk-thread-only), and **never mutate `App` state** (`self.focuses`,
`self.workspace`, ...). The pattern every call site follows: take a
snapshot of whatever `self` state the computation needs *on the Tk thread*
before calling `run_bg`, compute against that snapshot inside `work`, and
apply the result to `self` inside `on_done`, which always runs on the Tk
thread, so it's the only place mutation happens. A worker is free to
construct plain-data results (`Focus` instances, `ParsedFocusTree`s) since
`App` doesn't adopt them until `on_done` inserts them into its own
dicts/lists.

`make_progress(widget, fn)` returns a callable safe to invoke from a worker;
calling it marshals `fn(*args, **kwargs)` onto the Tk thread via
`_safe_after`, in call order. `progress_modal(parent, title, *, determinate=True,
cancellable=False)` opens a small `Toplevel` with a status label and a bar,
`grab_set()`, and `WM_DELETE_WINDOW` blocked. The handle always exposes `cancelled`
(a `threading.Event`) and `request_cancel()`. Import, export, and Save All
leave `cancellable` off.

`_safe_after`/`_safe_after_idle` (`ui/widgets.py`) only swallow
destroyed-widget `AttributeError` and `TclError`, not arbitrary exceptions
from the scheduled callback. A bare
`except Exception` there would silently eat bugs inside `on_done`/`on_error`
instead of surfacing them.

### The modal-grab invariant

`progress_modal`'s `grab_set()` isn't just UX polish: it's what makes it
safe for a worker to read a snapshot of `self.focuses` (or build `Focus`
objects) without the user mutating the live dict concurrently on the Tk
thread. Every `run_bg` call site that reads or builds against `self.focuses`
holds a `progress_modal` (or an equivalent grab) for the duration.

That grab also keeps the workspace snapshot stable while a worker builds
focuses with IDs from a detached `FocusDocument`. The live document is updated
only after the worker returns.

Cancel is cooperative, not a kill. `make_cancel_handle` and
`batch_load_trees` live in `focus_tree/batch_load.py` with no Tk objects.
`cancellable=True` (Load All Trees and mod loading) adds a Cancel button and
routes window-close to that handle. Neither destroys the window nor drops the
grab; they set `cancelled` so the worker can stop between files or scan steps.
For tree batches, `batch_load_trees` returns the results it already built and
`on_done` applies that partial load. It looks up the names of all their focuses
in one pass at the end, which takes about a second for Millennium Dawn. Mod
scans instead poll between scan steps and for every entry of the GFX inventory
walk, then check once more before marking the candidate loaded. A cancelled scan
returns `None`, and the completion callback checks the event again, so a cancel
that lands during the last step or after the worker returns still leaves the
loaded mod installed. `run_bg` does not take a cancel token: `work` stays a
zero-arg callable that closes over the event. `Future.cancel()` only drops
queued jobs, and skipping `on_done` would throw away a completed result.

The mod-load candidate has a fresh graphics catalog and no image cache. Its
worker never reads, receives, or mutates `App.images`, so
cancelled, failed, or superseded scans preserve the loaded mod and its warm
PhotoImages. A scan step that raises a file or parse error is logged and
skipped, and the remaining steps still run. A current successful completion
adopts candidate scan data on Tk (`ModIndex.adopt_scan`), evicts old cached
images there, and retains those references until the completion callback
finishes. The candidate catalog continues the loaded catalog's generation
count, which image brokers compare to drop stale results. A lifecycle resource
clears the live image cache on Tk during application shutdown before Tcl
teardown. Adoption discards the replaced graphics catalog without persisting
its pending cache snapshot on Tk. Mod files are already saved; only a disposable
scan cache may need rebuilding when that mod is loaded again.

### Executor lifecycle

`get_executor()` creates the pool on first use and returns the same
instance after that. `shutdown_executor()` (`wait=False,
cancel_futures=True`; `cancel_futures` needs Python 3.9+, well under this
project's 3.14 floor) is wired into `_on_app_close` so pending background
work doesn't block process exit; it's idempotent and safe to call from
tests.

The background pool the modernized UI uses (the mod scan and image decoding)
is `core/concurrency.py`'s `DaemonThreadPoolExecutor`, handed out through
`ApplicationLifecycle.executor`. Its workers start as **daemon** threads on
purpose (`core/concurrency.py:58`). App close is now a graceful lifecycle
close (resources released through `ui/lifecycle.py`), not the old
`os._exit`, so a non-daemon worker still draining its queue would keep the
process alive after the window is gone.

Parsing, building, and export remain thread-agnostic pure functions with no
opinion on which thread calls them. `run_bg` is what decides that they run
off the Tk thread for `_load_all_trees`, `_import_txt`, `_import_drawio`, and
all focus-tree exports. `focus_tree/export_plan.py` owns the plain-data export
plans and sequential worker execution. The Tk shell resolves dialogs and
snapshots its state before submission, then reports results and calls
`App.note_mod_file_written` on the Tk thread after each successful atomic write.
`performance.md`'s GIL guidance still applies: threads here buy UI
responsiveness, not parse concurrency, which is why multi-file work processes
files sequentially rather than fanning out across workers.

### Focus Spotlight presentation

`ui/focus_spotlight.py` owns presentation; `ui/focus_actions.py` keeps the
captured target and delegates to the existing editor/action handlers. On
Windows, a translucent owned Toplevel dims the application's client area and
another Toplevel uses `-transparentcolor` for the space between the artwork,
labels and rounded buttons. Linux and macOS use the same controls on a solid
dark surface without requesting the Windows-only Tk attribute. Both windows
are transient to the app; the foreground is raised and focused after the veil
to preserve Windows stacking order.

`spotlight_layout` computes zoom-independent radial geometry and reflows to
rows on narrow windows. A scroll viewport and keyboard traversal
keep every action reachable in short windows. The image broker loads the
selected GFX at 140–168 logical pixels, preserving aspect ratio and alpha;
missing artwork retains the focus's own fallback symbol. Closing releases the
broker owner and modal grab, then restores the original view and keyboard
widget without a document edit or undo entry. Background clicks dismiss
without passing through to the editor, including Windows color-key holes.

CI runs the same Spotlight smoke on Linux, Windows and macOS, covering
resizing, keyboard traversal, dismissal and all six existing handlers.

### Project navigation (#332, phase 2)

The project sidebar groups focuses by their existing `tree_idx` and retains each
extra tree's type and source path. It never infers country ownership, edits the
shared/joint registry or changes export paths. Single selection reveals a focus;
Enter, double-click or Shift+F10 opens the existing Spotlight. Treeview arrow keys
expand/select without reaching canvas nudge bindings. Selection and content-tool
switches use the contextual editor's flush boundary; invalid drafts remain intact.

The supplied transparent sidebar symbols live under `ui/assets/sidebar/` and load
through Tk alone. Tk draws all text, backgrounds, accents and selection states.
The project bar retains save/validate/export; canvas commands wrap above the canvas.
Resource discovery lists existing localisation, graphics and scripted-effect source
files on a worker. Enter on a file reveals its containing folder. Listing those
three folders reads no file contents, and no discovery writes files. Unloaded, empty
and failed discovery states are explicit. Refresh beside PROJECT reruns discovery
after external file changes.

The Focus Trees explorer group also lists unopened `.txt` files discovered under
`common/national_focus/`, including subdirectories. This is the one scan that reads
contents: `discover_focus_files` reads every `.txt` there once per mod root or
Refresh, on the worker, with the tolerant `read_file_with_encoding`, and looks for
real block declarations (comments and quoted strings are ignored) so utility files
are excluded. It does not parse or build any focus. The entries
are source filenames,
not guessed country ownership or parsed tree IDs. Enter/double-click delegates to
`App._import_txt(path=...)` with the same draft/save/discard guards as Import > Focus Tree (.txt).
Loaded main/shared/joint source paths are excluded from the unopened list. A
persistent New Focus Tree button uses the existing setup dialog after flushing
pending edits. The inventory is cached with other mod source discovery.

Validation table styling is local to Val.Treeview in
`editor_chrome.configure_validation_style`. Its table area and heading border
avoid native white fills. The one `theme_use` call is in
`chrome_style.install`, before any style is configured: a later call would drop
the project explorer's styles elsewhere in the same Tk interpreter.

## Color themes

`ui/theme.py` names every color the app draws as a role (`theme.BG_PANEL`,
`theme.TEXT`, ...), 72 in all, with four presets: Dark Professional (the
default), Cursor Dark, Monokai and Nord. Code reads `theme.ROLE` at the moment
it builds or draws. `apply_theme()` rebinds the module attributes in place, so
the next build or redraw uses the new palette. A `from hoi4cm.ui.theme import
TEXT` copy, a module or class constant, or a default argument of a top-level
function would keep the old color; `tests/test_theme_reads.py` fails on all
three and on any `#rrggbb` literal outside `theme.py`.

`ui/theming.py` switches a running app. `apply_theme()` returns an old-to-new
color map, and `recolor_tree()` walks every widget, Toplevel, canvas item, text
tag, menu entry, Treeview tag and the app's ttk styles, swapping any color in
the map. That only works because each preset gives every role its own value;
`theme._unique` enforces it and `tests/test_theme.py` checks it. The event and
decision previews use fixed `GAME_*` constants, which no preset may reuse, so
the recolor pass leaves them alone. `App._set_theme` runs the switch, saves
`AppConfig.ui_theme`, and redraws the canvas. The saved theme is applied before
the splash and before `App` builds any widget.

`ui/chrome_style.py` polishes Tk's classic widgets once, for the whole app.
`install()` runs first in `App._build_ui`: it switches ttk to `clam` (the only
built-in theme that honours field and arrow colors) before any other style is
configured, styles comboboxes and scrollbars, and binds `<Map>` on Button,
Radiobutton, Checkbutton, Entry, Spinbox and Listbox. On first map a widget's
unfocused ring takes its parent's background, so the platform's light default
no longer draws a pale box on dark panels, and radio and check buttons switch
to antialiased indicator images in theme colors. `refresh()` redraws those
images after a theme switch. `tk.Scrollbar` is native on Windows and ignores
colors, so code builds `ThemedScrollbar` instead; `tests/test_chrome_style.py`
fails on a new `tk.Scrollbar(` and on font family literals, which come from
`theme.UI_FONT` and `theme.MONO_FONT`.

`ui/canvas_scroll.py` answers the wheel and a touchpad. Whatever scrolls and is
not one of Tk's own lists or text boxes is a `ScrolledCanvas`. One binding for the
whole app looks for the canvas under the pointer, so what stands on a form needs no
binding, and what is added to it later scrolls too. A list or text box on a form
comes first while it has more to show. Since Tk 9, which the Windows and macOS
builds have, a touchpad sends `<TouchpadScroll>` and no longer `<MouseWheel>`.
`bind_wheel` binds both, and the focus tree zooms with it.
`tests/test_canvas_scroll.py` fails on a `<MouseWheel>` anywhere else.

The Settings page (`settings_dialog.open_settings`) is a frame placed over the
canvas host, not a Toplevel. `EditorChrome.navigate` opens it for "Settings" and
removes it on any other navigation, and `App._settings_page_open()` keeps the
tree's keyboard shortcuts from editing the hidden tree.

## Keyboard shortcuts

`ui/shortcuts.py` holds every main-window shortcut in one table (`SHORTCUTS`):
its keys, its menu group, its label, and whether it waits while the Settings
page is open (`tree`) or also while the user types in a field (`canvas`).
`App._build_keybinds` hands `bind_shortcuts()` one action per bound id and fails
on a missing or unknown one. Each `Ctrl` letter is bound in both cases, so Caps
Lock does not break it, and on macOS with Command too. The menus read their key
hints from `hint()`, and Help > Keyboard Shortcuts (`open_shortcuts_dialog`)
lists the table. `tests/test_shortcuts.py` fails on a hard-coded hint in
`menubar.py` and on a key the user guide's shortcut page leaves out.

The window that edits a focus gets the same keys from `bind_in_editor()`. Any other
window that needs a key binds `sequences("Ctrl+D")` and not `<Control-d>`, and asks
`ctrl_held()` about a click, so that Command works there, too. `bind_text_keys()`
changes the keys of Tk's text fields that don't fit the table.

## Live language switching

`ui/retranslate.py` switches the UI language the same way, without rebuilding a
window. `build_translation()` pairs each key's text in the old locale with its
text in the new one (keys missing from a locale read as `en.json`), and
`retranslate_tree()` walks every widget label, menu entry, notebook tab,
Treeview heading, window title and live `Tooltip`, swapping text that matches.
A text with `{placeholders}` matches as a pattern and keeps its values. Two keys
can share one text in a language, so each place remembers the key it last
matched and keeps it on the way back. Entries, text boxes, combobox values and
canvas items are user data and are never touched; a label bound to a
`textvariable` is left to its owner. `App._set_language` runs the switch,
retitles `EditorChrome.titles`, and redraws the canvas. Menu dropdowns are built
from `tr()` each time they open, menu buttons `remember()` their key (French
translates "Edit" two ways), and the tool row reflows when a button's width
changes, so longer German labels do not overlap.
