# Testing

Both CI and pre-release builds run the frozen executable with `--smoke-test`
before uploading it (60-second timeout; Xvfb on Linux). This creates and
destroys a hidden Tk root with a ttk widget and a Pillow picture without
launching the editor. It catches packaging failures that source tests cannot
see, including the Tcl/Tk 9 embedded-library incompatibility in PyInstaller
6.21 and modules that only Pillow's C code imports. The check lives in
`src/hoi4cm/ui/startup_check.py`.

Run `pytest --collect-only -q` to list the tests under `tests/`.
`pyproject.toml`'s `[tool.pytest.ini_options]` puts `src/` on `pythonpath`
and scopes `testpaths` to `tests/`, so `pytest` from the repo root just
works. On import, `tests/conftest.py` replaces HOME with a temporary
per-run home before test modules are collected, then restores the original
environment and removes the temporary tree at session end. On Windows it also
sets USERPROFILE because that is what `expanduser("~")` prefers. The same
module forbids Tk construction (see "The headless rule"). Plain helpers
shared by several test files are imported by bare name: `tests/builders.py`
holds sample records, `tests/ui_fakes.py` holds `AppFake`, and
`tests/focus_tree_helpers.py` holds the raw-effect renderer and structural
summary used by both exporter suites. `tests/source_scan.py` shares the sorted
package source inventory and caches each file's AST call nodes
for the translation and undo-label guards. The guards keep separate assertions.
Mypy and Pyright also include `tests/` on their search paths so standalone
benchmarks can import these doubles. Everything else lives in the file that
uses it.

## Two suites

```sh
pytest                    # headless: logic, no display, about 5 seconds
xvfb-run -a pytest -m tk  # Tk smoke: tests/test_tk_smoke.py, about 2 seconds
```

`pyproject.toml` deselects the `tk` marker by default, so plain `pytest` never
runs the smoke. The two never share a process. Tk objects that a worker
thread garbage-collects abort the interpreter (#319), and the headless suite
uses worker threads.

## The headless rule

`tests/conftest.py` replaces `tk.Tk.__init__` for every test not marked `tk`.
A test that builds a root fails with "Tk construction is forbidden". This is
the point of the suite: put logic in a pure function and test that. Three
shapes cover what is here:

- **Pure modules** (`focus_tree/`, `models/`, `script/`, `mod/`, `data/`,
  `core/`, `editor/`, `wizards/_generators.py`) are called directly.
- **Pure helpers inside a widget module** are imported and called without
  building the widget: `visible_row_range` and `row_pool_size` in
  `ui/focus_list.py`, `is_loadable` in `ui/checklist.py`,
  `relativize_to_mod_root` in `ui/settings_dialog.py`.
- **App and mixin methods** run unbound against a fake host. `AppFake` in
  `tests/ui_fakes.py` hosts the canvas, effects and mod-loading mixins with
  mocked widgets and gets its canvas-owned state from the same shared
  initializer production uses (`CanvasMixin._init_canvas_state`), so the
  fake's contract matches the real host (defaults pinned by
  `tests/test_canvas_state.py`); monolith methods are called as
  `App._save(fake)`.
  `hoi4cm.ui.app_contracts` checks the real `App` against the mixin protocols.

`tests/test_tk_smoke.py` is the one file marked `tk`. It builds the real `App`
once and calls each command that opens a dialog, asserting a non-empty
Toplevel appears. That catches the NameError-on-click class (#45). The same
file checks the wizard layout, live previews and clipboard, and the focus and
wheel-zoom callbacks. Those need real widgets and must not share a process
with the headless suite. Add a dialog to
its parameter list when you add one. Do not add click-through tests.

## Coverage

`pytest --cov` measures the `hoi4cm` package, with branch coverage on. The source
is set in `[tool.coverage.run]` in `pyproject.toml`; `--cov` without a value uses
it. `pytest --cov --cov-report=term-missing` prints per-file gaps.
CI then runs the Tk smoke in a separate process and appends coverage for
`ui/project_sidebar.py`, `ui/focus_editor.py`, `ui/editor_chrome.py`,
`ui/dropdown.py`, `ui/theming.py` and `wizards/_layout.py`.
Those stay in the package floor; Tk execution does not raise the headless
`app.py` measurement. The filtered reports keep independent floors rather than
one blended percentage. `ui/dialogs.py` and `wizards/_search_list.py` are
measured the same way:

```sh
xvfb-run -a pytest -m tk --cov=hoi4cm.ui.dialogs \
  --cov=hoi4cm.wizards._search_list --cov=hoi4cm.ui.project_sidebar \
  --cov=hoi4cm.ui.focus_editor --cov=hoi4cm.ui.editor_chrome \
  --cov=hoi4cm.ui.dropdown --cov=hoi4cm.ui.theming --cov=hoi4cm.wizards._layout \
  --cov=hoi4cm.ui.canvas_scroll --cov-append
coverage report --include='src/hoi4cm/*' --fail-under=91
coverage report --include='src/hoi4cm/app.py' --omit='build/*' --fail-under=34
```

Measured with that Tk coverage appended: 92% for the package and 44% for the
headless `app.py`. The floors remain 91% and 34%. These are floors, not
targets: raise them as coverage climbs. `app.py` has its own report because its
size would hide a drop in the rest of the package. It is under `omit` in
`pyproject.toml`, and `--omit` on the command line replaces that list.

The package floor leaves out most modules that build Tk widgets. They are
listed under `omit` in `[tool.coverage.report]`: the wizard dialogs, the
canvas, the browsers, the menubar and toolbar, and the other widget modules.
The headless suite reaches 2% to 77% of each, so including them would turn
the floor back into a number nobody can move. `tests/test_coverage_gates.py`
fails if an omitted module does not import tkinter, so a pure module cannot
be hidden there. A new pure module is gated automatically. A new widget
module needs either real Tk coverage, as the project sidebar, focus editor and
editor chrome have, or an entry in `omit` if its logic is already covered
through extracted helpers.

The way to raise real coverage is extraction: move logic out of a dialog
closure into a pure module (the `_generators.py` pattern), where it is gated
at once. Without the omit list the headless package figure is 47%. The Tk
tests removed in the headless cut brought that to 75%, but added only 9
statements across the non-widget modules.

To see the widget modules too, override the list with a pattern that matches
nothing: `coverage report --omit=none --include='src/hoi4cm/*'`.

The additional gate
`pytest tests/test_wizard_generators_*.py --cov=hoi4cm.wizards._generators
--cov-fail-under=95` keeps the wizard script/loc renderers near-fully
covered.

## The effect, trigger and modifier lists

`tests/test_script_lists.py` checks every entry of `EFFECT_DEFS` and
`TRIGGER_DEFS`: the fields fit the `script`, everything you can type or choose
reaches it, and the game knows its statements. `tests/fixtures/game_names.txt` has
the names of all effects and triggers for that. They are the `## name` headings of
`effects_documentation.md` and `triggers_documentation.md`, which the game writes
and Millennium Dawn keeps in `resources/documentation/`. Take them over again when
the mod updates those files.

The test doesn't know which fields a statement has, or whether Millennium Dawn still
has one of its scripted effects. To check that, write the script of the entry into
a focus, a scripted trigger or an idea in a copy of the mod and run
[cwtools](https://github.com/MillenniumDawn/cwtools-vscode) with the rules of
[cwtools-hoi4-config](https://github.com/MillenniumDawn/cwtools-hoi4-config) over it:

```sh
cwtools validate --game hoi4 --directory <copy of the mod> --rules <rules>/Config
```

## UI translations

Every `locales/*.json` file is a language. `hoi4cm.core.i18n.discover_languages()`
builds `I18N_LANGS` from the directory at import, English first, and each file
names itself in Settings through `_meta.display_name`. To add a language, copy
`locales/en.json`, translate the values, and set `_meta.display_name`. A file
with no display name is listed under its code. A file that cannot be read is
skipped with a warning. `_meta` is never a translation: `tr()` cannot return it.

`tr(key, default)` falls back to the inline English default, so a missing key
never fails at run time. `tests/test_i18n_keys.py` is the guard. It reads every
`tr()` call in `src/hoi4cm` with `ast` and checks
that:

- each JSON key is unique, so a repeated entry cannot silently replace a
  translation;
- every literal key is in `locales/en.json`, and every key in `en.json` is used
  by some call (orphans fail);
- every string-literal default matches the `en.json` value for its key. A
  default that is not a string literal is not compared;
- every file-dialog filter label, a `("label", "*.ext")` pair, goes through
  `tr()`;
- every locale file has exactly the keys of `en.json`, apart from `_meta`, with
  the same named placeholders;
- every call supplies the placeholders its English text names, and none passes
  `key=` or `default=`, which collide with the parameters of `tr()`.

A call whose key is built at run time (an f-string or a variable) is invisible
to the scan. Each one is listed in `DYNAMIC_KEYS` in the test with every key it
can produce, and a new or changed dynamic call fails until it is listed. Undo
labels work the same way: the stack keeps English identifiers, and
`hoi4cm.ui.undo_labels` maps them to keys when the toast is shown.

## Fixture / isolation patterns

Every module with import-time or process-lifetime state needs isolation, or
state leaks between tests. The patterns here are:

- **Pytest-startup HOME isolation.** `tests/conftest.py` installs a temporary
  HOME while the conftest is imported, before collection imports application
  modules. This keeps import-time logging, config reads, scan-cache paths, and
  autosave paths out of the real user home for the entire run. A subprocess
  regression test (`tests/test_home_isolation.py`) proves that sentinel files
  in the initial HOME are not changed.

- **Module-state snapshot/restore.** `tests/test_logger.py`'s `log_state`
  fixture saves `sys.excepthook`, the excepthook-installed flag, and the
  error callback before a test, yields, then restores all three and clears
  the error buffer. Use this shape for anything that mutates a module
  global as a side effect (see "Module-level singletons" in
  `architecture.md`).
- **Per-app mod state.** Construct a fresh `ModIndex`, `AppConfig`, and
  `SpriteImageCache`, or use `tests/ui_fakes.py`'s `AppFake`, rather than
  patching a singleton. `tests/test_mod_isolation.py` checks independent
  owners, frozen scan settings, and worker scans that cannot import Pillow
  or Tk. Cancellation and image-lifetime tests keep cached images on the Tk
  thread through success, failure, supersession, and shutdown. The old
  `mod_state_isolation` snapshot fixture is gone.
- **Missing Pillow.** Image-gate tests opt in to `missing_pillow` from
  `tests/conftest.py`. It intercepts Pillow imports through monkeypatch and
  restores the import function at teardown. Tests still control install opt-in
  and installer outcomes themselves.
- **Monkeypatch of module path constants.** `tests/test_config.py` points
  `config.CONFIG_PATH` at a `tmp_path` file via `monkeypatch.setattr`
  before calling `cfg_load`/`cfg_save`, so no test ever touches the real
  `~/.hoi4_focus_maker.json`. `tests/test_scan_cache.py`'s `cache` fixture
  does the same for `scan_cache.STATE_DIR`.
- **`tmp_path` mod trees.** `tests/test_mod_context.py`'s `mod_tree`
  fixture writes a small but realistic directory tree (`common/national_focus/...`,
  `gfx/interface/...`) under `tmp_path`, then scans it and asserts on the
  resulting fields on an injected `mod_index` fixture. It also carries an
  autouse `isolate_scan_cache`
  fixture so the scanner's SQLite cache never touches `~/.hoi4cm`.
- **Parametrized round-trips.** `tests/test_focus_tree_roundtrip.py` checks
  parse -> build -> export -> reparse stability: the exporter normalizes
  whitespace, so the guarantee it checks is that a second export equals the
  first, plus that structural fields and known content survive. Its
  related builds reuse a `BuildContext` allocator, while standalone builds use
  their own context, so IDs stay local and independent of test order.

## Golden-fixture tests for the focus-tree pipeline

`tests/fixtures/focus_trees/*.txt` are small hand-written files, each one
isolating a single importer behavior: a `focus_tree = { }` wrapper with
prerequisite OR/AND groups and mutex, bare top-level `focus`/`shared_focus`
blocks with no wrapper, a `country` block with deliberately irregular
formatting (to check verbatim capture), a country-tag-matching `offset`
block, a file with a missing closing brace that still gives every focus,
and `scanner_edge_cases.txt` — braces and
hashes inside quoted strings, an icon path ending in a backslash, and
comments in every position one can appear, which is what the regex scanners
in `script/syntax.py` have to get right (see the scanner rewrite note in
`performance.md`). `tests/test_focus_tree_fixtures.py` parses and builds
each one and compares the result against a committed golden JSON under
`tests/fixtures/focus_trees/golden/`.

The comparison normalizes before asserting: focuses are keyed by name
instead of numeric id (IDs belong to the document), and
`prereqs`/`mutex` id-lists are remapped to names for the same reason. Group
structure and ordering are left alone since OR-group membership and AND
ordering are semantically meaningful.

To regenerate a golden after an intentional behavior change: write a small
script that parses+builds the fixture with `hoi4cm.focus_tree.parse_focus_tree`
/ `build_focuses`, dumps the same normalized shape `test_focus_tree_fixtures.py`
compares against, and overwrites the JSON. Only do this after confirming the
new output is actually correct: the golden is a regression guard, not a
source of truth.

`tests/test_focus_tree_roundtrip.py` extends the same fixtures through
`export_focus_tree` and back, checking export idempotence and structural
field survival. `country_raw` and `tree_extras` (unrecognized `focus_tree`
wrapper keys — `default`, `reset_on_civilwar`, `initial_show_position`, ...)
are both written verbatim by `export_focus_tree` and `export_main_tree`,
mirroring how `_script_extras` preserves unknown per-focus keys; dedicated
tests in `test_focus_tree_roundtrip.py` and `test_focus_tree_export_main.py`
cover both fields, falling back to the canned `country` block only when
`country_raw` is blank (a brand-new tree with nothing captured on import).
`country_raw` capture at parse time is checked directly in
`test_focus_tree_fixtures.py`; `tree_extras` capture is checked in
`test_focus_tree_parse.py` (it's not part of the golden-fixture `meta` shape).

## One-off comparison against a real mod

Some changes (e.g. converging a duplicated parser in the monolith onto
`focus_tree/parse.py` + `build.py`) need validation against real, large,
occasionally-malformed mod files before the old code path can be deleted;
the committed fixtures above are necessarily small and can't stand in for
that. The pattern used for the `_import_txt` convergence:

1. Import `hoi4cm.app`. This works with no display: only `main()` creates a
   window.
2. Run the old code path and the new `parse_focus_tree` + `build_focuses`
   path over the same file, normalized the same way as the golden-fixture
   tests above (name-keyed, id-lists remapped to names).
3. Diff every field and report every divergence with a concrete example,
   rather than stopping at the first mismatch. Recurring root causes (e.g.
   one block type silently unsupported) usually explain many files at once.
4. Run it over the committed fixtures, then over every `.txt` file in a real
   mod's `common/national_focus/` (this machine keeps a Millennium Dawn
   checkout at `/mnt/Linux/Millennium-Dawn` for exactly this). Never modify
   files under that path; it's read-only reference material.

This script is a one-off and doesn't get committed. Write it under the
session scratchpad, or a local `/tmp` directory, and throw it away once the
divergences are resolved (either fixed in `parse.py`/`build.py`, or, if the
old code was buggy and the new behavior is a strict improvement, documented
in `monolith-migration.md` instead of "fixed"). The `_import_txt` run found
105/110 exact matches over Millennium Dawn's `national_focus/` directory;
the other 5 all traced back to one cause: the old importer never recognized
bare `joint_focus` blocks, so files that are joint-focus-only, meant to be
loaded via "Load Joint Tree" rather than "Import Focus Tree", either failed
to import at all or mis-resolved positions chained through an unrecognized
anchor. That's a pre-existing gap the new path closes rather than a
regression, so it was documented rather than reverted.

## Platforms

The Tk smoke needs a display. On Linux run it under `xvfb-run -a` so nothing
opens on your desktop (`sudo apt-get install xvfb xauth` on Debian/Ubuntu).
CI runs `pytest -m tk` on Linux under Xvfb and on native Windows. Native macOS
runs it after a merge and on `v*` tags.
The Spotlight cases run on every platform: Windows checks color-key
transparency; Linux and macOS check the solid dark surface. All three run
the same action, keyboard, resizing and dismissal assertions. The 200% DPI
smoke raises the window maximum before App construction and fixes both size
limits at its required 1440×1000 client area. This keeps native screen-height
fitting from shrinking the layout viewport on small runner desktops. The
Spotlight reflow case separately covers resizing a normal app window.

The separate `windows-permissions` job runs `tests/test_cache_permissions.py`
and then the Tk smoke in separate processes on native Windows. Both new-cache
and existing-cache cases inspect real directory and database DACLs. The
`macos-tk` job runs the Tk smoke on native macOS for `v*` tags. On a push to
`main` the macOS build in `pre-release.yml` runs it instead, so the CI run that
pre-releases wait for needs no macOS runner.

Pull requests run nothing on macOS. GitHub cancels a macOS job when no runner is
free for about 15 minutes, and that marked good pull requests as failed. A bug
that only macOS shows therefore appears after the merge, as a failed macOS build
in the Pre-release run. A release and a pre-release publish nothing unless the
macOS smoke, the Windows job, lint and the Linux tests all pass.

## What is not automated

Most widget behavior still needs manual checks: canvas drawing and culling, the
virtualized list and thumbnail pools, dialog flows (confirm, browse, the
button press that starts a save), keyboard focus, grabs, and the tutorial
walk. The smoke proves each window builds and exercises Spotlight actions,
keyboard navigation and dismissal. The checklists below cover the rest by
hand, and each one is a candidate for extraction into a pure function
with a headless test.

What a wizard save writes is the worked example: the four mod save paths
live in `wizards/_saves.py` and `tests/test_wizard_saves.py` checks them
against `tmp_path` trees (see `wizards.md`).

No test starts the editor's main loop. The entry point is checked with
`--smoke-test`, both in the Tk smoke and against the frozen executable.

## Manual verification

Run against the real Millennium Dawn mod (this machine keeps a checkout at
`/mnt/Linux/Millennium-Dawn`), not a synthetic small mod, since the scale
targets in `performance.md` only show up at MD's size:

- Cold load (no scan cache) and warm load (second load, cache hit) of the
  mod, comparing scan time and the summary counts.
- Import the largest tree (`usa.txt`, 776 focus blocks) standalone.
- "Load All Trees" across the full `common/national_focus` directory while
  interacting with the canvas (pan/zoom) during and after the batch.
- Cancel a Load All Trees batch mid-run. The modal stays up until the
  current file finishes, then already-parsed trees stay loaded and the
  summary says it was cancelled.
- Repeat edit, move, and undo five times (`edit/move/undo x5`),
  watching for undo-stack correctness and canvas redraw glitches.
- Export to a scratch copy of a file and diff it against the original to
  confirm the round-trip didn't drop or reorder fields.
- Export into a **read-only directory** (`chmod 555` a scratch copy of
  `common/national_focus/`). The export must raise a "Write Failed" dialog
  naming the file, add one entry to the in-app error log, show no success
  dialog, and leave both the `.txt` and the loc `.yml` byte-identical. The
  atomic/rollback behaviour itself is covered headlessly
  (`tests/test_workspace_files.py`, `tests/test_monolith_export.py`); this
  checks the dialog actually reaches the user.

### Phase 8: viewport culling checklist

`tests/test_viewport.py` and `tests/test_scene_index.py` cover the culling
math. Applying it to a canvas has no automated test, so these need the real
`App` and a loaded tree (event bindings, undo, mod reload, the minimap widget):

- Pan a focus off screen and back. No ghost position (it should redraw at
  its real coordinates, not a stale one), and its selection ring (if
  selected) is correct immediately, not one frame late.
- Drag a focus that's half on/half off screen across the edge.
- Create a mutex line to a partner that's off screen; confirm it draws (or
  correctly doesn't) as the partner crosses in and out of view.
- Right-click near each of the four viewport edges to place a new focus;
  confirm placement lands where clicked, not offset by a culling artifact.
- Cycle fit-all -> zoom in -> pan -> fit-all a few times.
- Load a >2,000-focus tree (or "Load All Trees" on Millennium Dawn) and
  check the minimap: dot positions still line up with the real canvas at
  that density, and the viewport rectangle tracks pan/zoom correctly.
- Reload the mod (File -> Load Mod again) while some focuses are panned
  off screen (culled), then pan back and confirm they redraw correctly
  with no stale `_culled`/`_items` state left over from before the reload.

### Issue #26: render-loop bookkeeping checklist

None of this has an automated test. These need the real
`App`, since what changed is *when* per-frame work is skipped:

- Pan (middle-drag / Ctrl+drag) a full viewport in each direction without
  releasing. The grid is generated one screen beyond the viewport, so this
  is the case that runs off the generated lattice; releasing must snap a
  full grid back.
- Toggle the grid off and on at several zoom levels, and zoom past the
  point where lines would smear (the `stepx < 4` cutoff) and back.
- File -> New / Clear All with a tree loaded, then redraw: the grid pool's
  items were destroyed with `cv.delete("all")` and have to be rebuilt.
- Zoom all the way out on a big tree (so tens of thousands of edges draw),
  then zoom back in. No stale line segments should remain visible.
- Unload one extra tree from the middle of a Load All Trees session and
  confirm every remaining tree's badge letter and colour re-numbers — that
  is the badge table being invalidated rather than the old per-call scan.
- Move focuses through every path that isn't `move()`: paste, undo/redo,
  align/distribute, draw.io import, apply-code in the Code tab. Each has to
  leave the canvas showing the new geometry. If one doesn't, run with
  `HOI4CM_SCENE_INDEX_VALIDATE=1` — if that fixes it, the path mutated a
  focus without bumping `FocusDocument.revision`.

### Phases 9-10: settings, menu sweep, GFX browser parity

These modules can be imported in CI, and pure settings helpers have headless
tests. Widget construction still needs a live `App` against a loaded mod:

- **Settings walkthrough**: open Settings from the Tools menu, change the
  mod path, a GFX directory, MD detection, and a locale, then close and
  reopen the dialog to confirm every field reloads with what was just set.
  Confirm `relativize_to_mod_root` still normalizes an absolute GFX path
  typed into a browse field down to a mod-relative one.
- **Menu sweep**: click every File/Edit/View/Tools/Help item at least once
  (including the "Recent" submenu with zero and with several mods loaded)
  and confirm each does what its tooltip says, the dropdown closes on
  outside click, and the accelerator shown next to each item still matches
  its bound keybind (`_build_keybinds`). With a focus selected, press each
  arrow key and confirm it moves one grid cell; repeat with a multi-selection
  and confirm the group moves together, then press an arrow toward an occupied
  cell and confirm nothing moves. Confirm Escape closes New Focus Tree, Load
  All Trees, and Set Edit Targets, and F1 restarts the tutorial. Confirm the
  error-log button still turns red after a deliberately triggered error and
  the mod label updates on load/unload.
- **First-launch tutorial**: start with `tutorial_disabled` absent, dismiss any
  autosave-recovery prompt, and confirm all eight translated steps appear in
  order. The File menu steps must pin the real dropdown open, highlight the
  intended rows, and leave those commands non-interactive. Resize or move the
  app between steps, finish with "Don't show this again" selected, restart to
  confirm it stays hidden, then use Help > Start Tutorial to relaunch it.
- **Toolbar sweep**: click every canvas toolbar button (+ Focus, Prereq, Mutex, Reveal Selected, Focus Actions, Tree Settings,
  Fit, zoom, Multi), Edit > Delete Selected and Edit > Clear All, the header's
  sidebar toggle and theme dropdown, `Ctrl+F`, and each content entry in the sidebar (Decisions, Events, Ideas,
  Dyn Mod), and confirm each opens the right dialog or performs the right
  canvas action. In Tree Settings, try +Shared, +Joint, Load All and Save All,
  and type into the Continuous Focus Position x/y fields, tab out, and confirm
  the value commits (`_commit_tree_settings`). Narrow the window until the
  toolbar wraps and confirm every button stays reachable by keyboard.
- **GFX browser parity**: from the sidebar's Icon GFX field, open the
  browser with a mod loaded (should show only `gfx/interface/goals/` and
  its subfolders) and with no mod loaded (should fall back to a folder
  picker, non-recursive listing). Confirm the Select button's dimmer
  highlight when re-picking the field's current value versus its brighter
  highlight on a new value. Separately, open the universal GFX browser from
  a wizard (e.g. the decision maker's icon browse button) and confirm its
  full folder list (decisions, ideas, goals, event pictures, flags,
  interface, custom) still all show up, unaffected by the sidebar picker's
  narrower scope.

### Project explorer, Spotlight and Edit Focus

The Tk smoke covers explorer navigation, search and expansion restore, selection
sync, multiple trees, resource and tree-file discovery, collapse and resize, a
simulated 200% DPI layout, the Spotlight actions and dismissal, adding and removing
effects, and the invalid-draft prompts. Two regressions are worth remembering when
changing this area:

- Validate must style only `Val.Treeview`. Calling `ttk.Style.theme_use("clam")`
  replaces the application-wide theme (`vista` on Windows) and drops the explorer's
  named styles.
- A rebuild of the explorer must not act on the selection it restores, or the canvas
  recenters on every search keystroke and document change.

Left to manual checks, because the smoke cannot see them:

- Enter on a source file opens the platform folder viewer (the smoke mocks
  `reveal_source`), on Windows, macOS and Linux.
- Moving the window between monitors with different DPI.
- Against Millennium Dawn: the Focus Trees group lists every tree file with the
  utility files excluded, and searching a country name finds its tree. The listing
  is cached text, so search does not rescan.
- Drag a focus in a tree of several thousand focuses and confirm the explorer does
  not stutter; it should not rebuild while only positions change.
