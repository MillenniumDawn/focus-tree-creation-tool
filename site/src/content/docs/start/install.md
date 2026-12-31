---
title: Install
description: Download a release build or run HOI4 Content Maker from source.
sidebar:
  order: 1
---

## Download a release

Download the file for your platform from the
[Releases page](https://github.com/MillenniumDawn/focus-tree-creation-tool/releases).
No Python install is needed.

| Platform | File |
| --- | --- |
| Windows | `HOI4ContentMaker.exe` |
| macOS | `HOI4ContentMaker-mac` |
| Linux | `HOI4ContentMaker-linux` |

Each release also carries a `SHA256SUMS.txt` you can check the download against.

On macOS and Linux, a browser download is not marked executable. Run
`chmod +x HOI4ContentMaker-linux` (or the macOS file) before you start it.

The Linux file needs glibc 2.39 or newer, for example Ubuntu 24.04 or Debian 13.
`ldd --version` shows which one you have. On an older system,
[run the app from source](#run-from-source).

### First launch

The builds are not code-signed, so Windows and macOS warn the first time you
run one.

- **Windows:** SmartScreen shows "Windows protected your PC". Click **More
  info**, then **Run anyway**.
- **macOS:** macOS refuses to open the file. Open **System Settings > Privacy &
  Security**, find the message about `HOI4ContentMaker-mac`, and click **Open
  Anyway**. You can also clear the download flag in Terminal:
  `xattr -d com.apple.quarantine HOI4ContentMaker-mac`.

### Pre-release builds

Every change merged to `main` is published as a GitHub pre-release with the same
three files. Use one if you need a fix before the next stable release. They are
test builds and can break.

Pre-releases use the odd minor version above the current stable one. With stable
at `0.4.x`, pre-releases are `0.5.x`.

## Run from source

You need Python 3.14 or newer with tkinter.

| Platform | tkinter |
| --- | --- |
| Windows | Included. Check "tcl/tk and IDLE" in the Python installer. |
| macOS | Included with the python.org installer. Homebrew Python can leave it out. |
| Linux | `sudo apt install python3-tk` (Debian, Ubuntu) or `sudo dnf install python3-tkinter` (Fedora) |

```bash
git clone https://github.com/MillenniumDawn/focus-tree-creation-tool.git
cd focus-tree-creation-tool
pip install ".[image]"   # optional: icon previews
python hoi4_content_maker.py
```

After the `pip install` step, `hoi4-content-maker` starts the app from any folder.

### Icon previews

Icon previews need Pillow. Without it the app still runs, and icons show as
placeholders. The `image` extra installs it, and release builds already include
it.

## Your settings and logs

- Settings: `~/.hoi4_focus_maker.json`
- Logs: `~/.hoi4cm/`

Both stay put when you update, so a new version keeps your settings.
