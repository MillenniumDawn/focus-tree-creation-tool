# AGENTS.md

Guidance for AI coding agents (opencode, Claude Code, etc.) working in this repo. `CLAUDE.md` imports this file (`@AGENTS.md`), so edit this one.

## What this is

A standalone Python/Tkinter desktop app for authoring Hearts of Iron IV mod content (focus trees, decisions, events, ideas, dynamic modifiers). It parses existing Paradox script, edits it visually, and exports wiki-accurate `.txt`/`.yml` files. Stdlib + tkinter only at runtime; Pillow and PyInstaller are optional extras.

## The one rule that shapes everything

**Do not grow `src/hoi4cm/app.py`.**

`app.py` is ~6.4k lines, down from the ~21k of the single file the app started as. What's left is essentially `class App(CanvasMixin, ModLoadingMixin, EffectsMixin, tk.Tk)` holding the Tk shells: dialogs, wiring, event bindings, and the one-line delegates into extracted modules. The sidebar form is the last big chunk still in it and is deliberately deferred (see `docs/dev/monolith-migration.md`, which calls the file "the monolith", for the full status table and why). When adding or refactoring, put the code in the `src/hoi4cm/` module that owns the subject and pair it with a test. Edits to `app.py` should be confined to bug fixes and the wiring needed to call into those modules.

## Commands

```bash
python hoi4_content_maker.py    # run the app (needs a display + tkinter)
python -m hoi4cm                # the same, once the package is installed

pip install ".[dev]"            # tests + linters
pytest                          # headless suite, no display needed
pytest tests/test_config.py::test_cfg_save_merges_existing_keys   # single test
sudo apt-get install xvfb xauth # Linux only: for the Tk smoke below
xvfb-run -a pytest -m tk        # Tk smoke: builds the real App and its dialogs
ruff check .                    # lint
black --check .                 # formatting
mypy                            # type check (src/hoi4cm + tests)
pylint src/hoi4cm tests scripts # lint (light gate on top of ruff/black; any message fails)
pre-commit run --all-files      # run all hooks once
pre-commit install              # run hooks on every commit

python build/build.py           # standalone exe (after pip install ".[build]")
```

CI runs ruff, black, mypy, pylint and pytest, all on 3.14 (the project's floor), and actionlint on the workflows.

A test that builds a Tk root fails unless it lives in `tests/test_tk_smoke.py`. Test logic through a pure function, not a widget.

## Layout

- **`hoi4_content_maker.py`**: a launcher that runs the app from a clone without an install. It puts `src/` on `sys.path` and calls `hoi4cm.app.main`. No code goes here.
- **`src/hoi4cm/app.py`**: `App(tk.Tk)`, its Tk-shell methods and one-line delegates, the deferred sidebar form, and `main()`. `__main__.py` calls `main()`, and the executables are built from it.
- **`src/hoi4cm/`** — the extracted package, organized by domain: `core/` (logger, config, paths, undo, i18n, concurrency, safe file/xml helpers, Pillow gating, `desktop.open_external` for every URL or folder the app opens), `models/` (`Focus`, `FocusDocument`, `EditorWorkspace`, sidebar-form snapshots), `focus_tree/` (parse/build/export, codec, operations, drawio, loc, batch load, export plans, pure validation), `ui/` (canvas, splash, menubar, toolbar, settings page, color themes, gfx browser, image pipeline, virtualized lists, error reporting), `wizards/` (the six authoring wizards + shared helpers + `_generators.py` + `_saves.py`), `mod/` (mod context, GFX catalog + writer, scan/workspace caches), `script/` (effects + syntax), `editor/` (project save/load, workspace autosave), `data/` (effect/trigger/modifier tables), `perf/` (profiling harness). New modules land in the owning subpackage, not a catch-all.
- **`scripts/`** — release tooling the workflows call: `versioning.py` (version arithmetic for both channels, and the table of every file that states the version) and `release_pr.py` (promotes `## Unreleased`). Linted and type-checked like packaged code, and tested under `tests/`. Not shipped in the executable — `build/` is the PyInstaller side.
- **`docs/dev/`**: developer docs, architecture, migration status, performance, testing, wizards. Start at `docs/dev/README.md`. They carry a maintenance rule: any PR that changes architecture, hot paths, or migration status updates the matching doc in the same PR.
- **`site/`**: the user guide, an Astro Starlight site with pinned versions and a committed lockfile. `.github/workflows/docs.yml` builds it on PRs and publishes it to GitHub Pages from `main`; Help > Documentation opens it (`DOCS_URL` in `src/hoi4cm/ui/menubar.py`, kept equal to the site's `site` + `base` by `tests/test_menubar.py`). A UI change that moves a menu, shortcut or workflow updates the matching page in `site/src/content/docs/`.

`app.py` imports canonical names straight from the `hoi4cm.core` facade (`from hoi4cm.core import (...)`), which re-exports the public names of every subpackage (data, focus_tree, models, ui, ...). There's no underscore-aliasing layer left. When you extract a new module, add the public name to the owning subpackage's `__all__`, and to `core/__init__.py`'s import list and `__all__` if `app.py` or a wizard needs it via the facade. Details in `docs/dev/architecture.md`.

## Conventions

- **Lint scope:** Ruff (`E,F,W,I,UP,B,D100,D104,RUF100`) and Black (line-length 88) cover all Python except `build/`; mypy and pylint cover `src/hoi4cm/`, `tests/` and `scripts/` only. Packaged code, `app.py` included, must pass all four; the root launcher must pass Ruff and Black. Config lives in `pyproject.toml` (`[tool.ruff]`, `[tool.black]`, `[tool.mypy]`, `[tool.pylint]`); `.pre-commit-config.yaml` wires them into pre-commit. Pylint's `disable` list is deliberate: it drops checks Ruff/Black already cover and false positives on Tk/dataclass/mixin patterns, so it stays a light gate. Mypy also checks functions without annotations in packaged code; never exempt a module from that. No file-wide `noqa` in code: it once hid the undefined-name check from all the wizards.
- **Logging, not print.** `get_logger("name")` for a `HOI4CM.<name>` child. User-facing errors go through `add_error()` so they reach the in-app error log.
- **Colors come from the live theme.** Read `theme.ROLE` (`from hoi4cm.ui import theme`) when you build or draw. No `#rrggbb` literals outside `ui/theme.py`, no `from hoi4cm.ui.theme import TEXT`, and no theme color in a module constant, class attribute or top-level default argument: each one freezes the color and breaks live theme switching. `tests/test_theme_reads.py` enforces all of it. Game-look previews use the fixed `theme.GAME_*` constants.
- **Lists of mod records build only the rows on screen.** Never pack one widget per decision, event, focus or file into a scrolling frame. The frame grows with the import, and X11 kills the app when it draws a widget taller than 32,767 px (#570). It also freezes the window while the rows are built and destroyed. Use `VirtualBlockList` (`ui/block_list.py`) for rows of different heights, a `_PooledList` subclass (`ui/focus_list.py`) for equal rows, `VirtualThumbnailGrid` for images, or a `ttk.Treeview`. When you find an old list that breaks this rule, replace it and delete the old row loop. Add a large case to `test_a_large_import_builds_only_the_rows_on_screen`, and try the biggest Millennium Dawn files, several in a row.
- **Tolerant file reads.** Mod files have mixed encodings — read them via `read_file`, never bare `open(...).read()`. To read a file you are about to change, use `read_existing_file`, which raises when the file is unreadable.
- **Preserve user data on round-trips.** Parse→export of an existing file must not drop fields. Test round-trips when touching the parser or exporters.
- **Frozen paths.** `~/.hoi4_focus_maker.json` (config) and `~/.hoi4cm/` (logs) are unchanged since the first release so existing users keep their settings. Don't rename them.
- New modules ship with a test under `tests/` (see `test_logger.py`/`test_config.py` for the isolation-fixture style) — only packaged code is covered.

## Releases

**Never bump the version and never add a version heading to `CHANGELOG.md` by hand.** On a branch, add your bullets under `## Unreleased`; the release pull request does the rest. `pyproject.toml`'s `version` is the single source of truth, and `scripts/release_pr.py` writes it, `src/hoi4cm/__init__.py`, `build/version_info.txt` and the README badge together — a test asserts all four agree, so moving one alone fails CI.

Publishing runs on two channels, neither of them from a developer's machine.

**Pre-release.** Every push to `main` publishes a GitHub prerelease with the three binaries and a `SHA256SUMS.txt` (`.github/workflows/pre-release.yml`), but only if `ci.yml` passed on that commit. A `gate` job finds that push's CI run, waits for it, and fails unless it succeeded; `publish` needs the gate. A commit that fails lint or tests publishes nothing, and re-running the Pre-release workflow after a CI re-run passes publishes it. GitHub cancels the macOS build when no runner is free for about 15 minutes. `retry-pre-release.yml` then re-runs it by itself, as long as the commit is the newest on `main`. Stable takes the even minors and pre-release the odd minor directly above, with the Actions run number as the patch: with stable at `0.4.1`, pre-releases are `0.5.<run>` (`prerelease_identity` in `scripts/versioning.py`). Only the Git tag carries the `-pre.<attempt>` suffix.

**Release.** `.github/workflows/release-pr.yml` regenerates `release/version-bump` from `origin/main` on every push, where `scripts/release_pr.py` promotes `## Unreleased` to `## [x.y.z] — <date>` and moves the version sources. That branch is force-pushed, so edits made on it are discarded — fix release notes in `main`'s `## Unreleased`. Merging it makes `.github/workflows/tag-release.yml` push `v<x.y.z>`, which triggers `ci.yml`'s `release` job for the build and publish. Releases stay on even minors, so a minor bump goes `0.4.x` → `0.6.0`; `ci.yml` rejects a tag on the odd pre-release line and skips any `-pre.` tag. Run `release-pr.yml` by hand with `release_type` to make it a minor or major.

Both the release PR and the release tag are pushed with a GitHub App token (`melon-release-bot`, secrets `RELEASE_PR_APP_ID` / `RELEASE_PR_APP_PRIVATE_KEY`), because a pull request or tag created with `GITHUB_TOKEN` triggers no workflow. Each mint step is guarded and `continue-on-error`, falling back to `github.token` — the PR still opens and the tag still pushes, they just won't trigger CI on themselves.

`ci.yml` runs lint and test on every push and PR. Tags build on Windows, macOS and Linux. PRs build on Linux, plus Windows when packaging inputs change, and never on macOS. A push to `main` builds nothing here, because `pre-release.yml` builds it.
Executables are never committed. Build deps are hash-pinned in
`build/requirements.txt`, and the lint/test toolchain including Pillow is
hash-pinned in `dev-requirements.txt`. Regenerate them with:

```text
uv pip compile --generate-hashes --universal --extra build pyproject.toml \
  -o build/requirements.txt
uv pip compile --generate-hashes --universal --extra dev \
  --extra image pyproject.toml \
  -o dev-requirements.txt
```
