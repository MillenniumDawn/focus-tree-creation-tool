# HOI4 Content Maker

> **A comprehensive GUI toolkit for creating Hearts of Iron IV mod content — no scripting knowledge required.**

![Python](https://img.shields.io/badge/Python-3.14%2B-blue?logo=python)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
[![License: CC BY-ND 4.0](https://img.shields.io/badge/License-CC_BY--ND_4.0-blue)](LICENSE)
![Version](https://img.shields.io/badge/Version-0.4.10-gold)

**User guide:** <https://millenniumdawn.github.io/focus-tree-creation-tool/>

---

## Overview

HOI4 Content Maker is a standalone Python/Tkinter desktop application that lets mod authors visually build and export Hearts of Iron IV game content. Instead of hand-writing Paradox script files, you work in purpose-built wizards that generate correct, wiki-accurate `.txt`, `.yml`, and scripted localisation files ready to drop into your mod.

### Wizards included

| Wizard | What it does |
| --- | --- |
| **Focus Tree Editor** | Visual drag-and-drop canvas for national focus trees. Place, connect, and configure focuses with a live code view. |
| **Decision Maker** | Full categories + decisions editor with live HOI4-themed preview, GFX icon picker, and import/export of existing `.txt` files. |
| **National Spirit Wizard** | Generates `ideas` blocks for national spirits/advisors with GFX browser. |
| **Dynamic Modifier Wizard** | Builds `dynamic_modifiers` entries with modifier pickers. |
| **Event Maker** | Multi-tab event editor with scripted localisation support, option builder, and effect picker. |

---

## Screenshots

> *Coming soon.*

---

## Requirements

| Requirement | Notes |
| --- | --- |
| **Python 3.14 or newer** | Tested on Python 3.14. |
| **tkinter** | Included with most Python installations. See platform-specific notes below. |
| **Pillow** *(optional)* | Enables GFX icon previews (`.png`, `.tga`). Without it the app still runs, but icons show as placeholders. |
| **pillow-dds** *(optional)* | Adds `.dds` texture support for icon previews. |

### Platform-specific requirements

| Platform | tkinter | Notes |
| ---------- | --------- | ------- |
| **Windows** | Included with Python installer | Make sure "tcl/tk and IDLE" is checked during install |
| **macOS** | Included with python.org installer | Homebrew Python sometimes omits tkinter — use the official installer |
| **Linux** | Separate package | `sudo apt install python3-tk` (Debian/Ubuntu) or `sudo dnf install python3-tkinter` (Fedora) |

### Installing optional dependencies

Image preview support is declared as the `image` extra in `pyproject.toml`:

```bash
pip install ".[image]"
```

Or install individually:

```bash
pip install Pillow          # image previews
pip install pillow-dds      # .dds texture support
```

---

## Installation

### Option 1: Pre-built executable (no Python needed)

Download the latest release for your platform from the [Releases](../../releases) page:

| Platform | File |
| ---------- | ------ |
| Windows | `HOI4ContentMaker.exe` |
| macOS | `HOI4ContentMaker-mac` |
| Linux | `HOI4ContentMaker-linux` |

Just download and run — no Python installation required.

> Executables are not committed to the repository. Each tagged release is built by CI
> (`.github/workflows/ci.yml`), which runs the tests and linters first, and the binaries
> are attached to the [Releases](../../releases) page along with a `SHA256SUMS.txt` you
> can check them against.

### Pre-release builds

Every push to `main` whose CI run passes is published as a GitHub prerelease
(`.github/workflows/pre-release.yml`) carrying the same three binaries and a
`SHA256SUMS.txt`. Pick one from the [Releases](../../releases) page if you want a fix
before the next tagged release — they are marked *Pre-release* there.

Pre-releases take the odd minor above the current stable version, so `0.5.x` is the
pre-release line for stable `0.4.x` and the patch number is the CI run. They are test
builds and may break; use a tagged release if you want something stable.

### Option 2: Run from source

```bash
# 1. Clone the repository
git clone https://github.com/MillenniumDawn/focus-tree-creation-tool.git
cd focus-tree-creation-tool

# 2. (Optional) Install image support
pip install ".[image]"

# 3. Run
python hoi4_content_maker.py
```

Running from a clone also picks up the `src/hoi4cm` package automatically — the launcher
adds `src/` to the import path at startup, so no install step is needed. After
`pip install ".[image]"` the `hoi4-content-maker` command and `python -m hoi4cm`
start the same application from any folder.

### Running tests and linters

```bash
pip install ".[dev]"
pytest                 # tests
ruff check .           # lint
black --check .        # formatting
```

`pyproject.toml` puts `src/` on the path for pytest, so the suite runs from a clean
checkout with no install. Tests live under `tests/`. Ruff and Black check all Python
code except the build scripts.

`pytest` is headless and needs no display. The one file that builds real windows runs
on its own: `xvfb-run -a pytest -m tk` (`sudo apt-get install xvfb xauth` on Linux).

CI runs the same checks on every pull request, then builds the three executables
(`.github/workflows/ci.yml`). A `v*` tag runs that whole gate and publishes the binaries
to Releases, so a release can't skip the tests. Every push to `main` whose CI run
passes additionally publishes a prerelease of the same binaries.

Releases are cut by merging the release pull request that `release-pr.yml` keeps open,
not by bumping the version by hand — see `AGENTS.md`.

---

## Documentation

The user guide lives at
<https://millenniumdawn.github.io/focus-tree-creation-tool/>, and the app opens
it from **Help > Documentation**. It covers:

- [Your first focus tree](https://millenniumdawn.github.io/focus-tree-creation-tool/start/first-tree/)
- [Focus Tree Editor](https://millenniumdawn.github.io/focus-tree-creation-tool/guides/focus-tree-editor/)
  and [Decision Maker](https://millenniumdawn.github.io/focus-tree-creation-tool/guides/decision-maker/)
- [Exporting to your mod](https://millenniumdawn.github.io/focus-tree-creation-tool/guides/exporting/)
- [Keyboard shortcuts](https://millenniumdawn.github.io/focus-tree-creation-tool/reference/keyboard-shortcuts/),
  [Settings](https://millenniumdawn.github.io/focus-tree-creation-tool/reference/settings/)
  and [Troubleshooting](https://millenniumdawn.github.io/focus-tree-creation-tool/reference/troubleshooting/)

The pages are Markdown under `site/src/content/docs/`. Build the site locally
with `npm ci --ignore-scripts` and `npm run build` in `site/` (Node 22.23.4 or
newer). `.github/workflows/docs.yml` builds it on pull requests and publishes it
to GitHub Pages from `main`.

---

## File Structure

```
hoi4_content_maker.py       ← starts the app from a clone, without an install
src/hoi4cm/                 ← application package, organized by domain
  app.py                    ← main window and entry point
  core/                     ← configuration, logging, paths, and shared services
  data/                     ← effect and trigger catalogues
  editor/                   ← project encoding and workspace autosave
  focus_tree/               ← focus-tree parsing, validation, and export
  mod/                      ← mod context, graphics, and workspace caches
  models/                   ← focus and document models
  perf/                     ← profiling helpers
  script/                   ← script syntax and effect helpers
  ui/                       ← canvas, widgets, dialogs, and shared UI
  wizards/                  ← content wizards and script/loc generators
scripts/                    ← release and versioning tools
  release_pr.py             ← prepares version-bump pull requests
  versioning.py             ← release version arithmetic
build/
  build.py                  ← cross-platform executable builder
  requirements.txt          ← hash-pinned build dependencies
.github/workflows/
  ci.yml                    ← lint, tests, platform builds, and tagged releases
  docs.yml                  ← builds and publishes the user guide
  pre-release.yml           ← builds prereleases from main
  release-pr.yml            ← prepares the stable release pull request
  retry-pre-release.yml     ← builds again when no macOS runner was free
  tag-release.yml           ← tags a merged stable release
tests/                      ← pytest suite
site/                       ← user guide (Astro Starlight, published to GitHub Pages)
docs/                       ← contributing guide and developer documentation
```

All application code is in the package; the root script only starts it.

---

## Contributing

CC BY-ND 4.0 does not grant permission to share modified versions. Before
publishing a modified fork or submitting code, read
[CONTRIBUTING.md](docs/CONTRIBUTING.md) and obtain separate permission from the
maintainers.

If you find a bug or have a feature request, please open an **Issue** on GitHub.

---

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for the full version history.

---

## License

Copyright © 2025 Millennium Dawn Team.

This repository is **source-available** under the
[Creative Commons Attribution-NoDerivatives 4.0 International License](LICENSE).
It is not open-source software under the conventional
[Open Source Definition](https://opensource.org/osd).

Subject to the licence terms, unmodified material may be copied and
redistributed, including commercially, with attribution. Adapted material may
be created for private use but may not be shared without separate permission.
The `LICENSE` file contains the complete terms and controls if this summary
differs from them.

---

## Acknowledgements

- [Paradox Interactive](https://www.paradoxinteractive.com/) — creators of Hearts of Iron IV
- [HOI4 Modding Wiki](https://hoi4.paradoxwikis.com/) — reference for all script syntax
