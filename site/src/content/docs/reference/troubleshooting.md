---
title: Troubleshooting
description: Fixes for common problems, and how to report a bug.
sidebar:
  order: 3
---

## Icons don't show in the GFX picker or on the canvas

- Load your mod first with **File > Load Mod**.
- Check the GFX paths in [Settings](/focus-tree-creation-tool/reference/settings/).
- Running from source? Install Pillow with `pip install ".[image]"`. Release
  builds already include it.

## "No module named tkinter"

This only happens when you run from source.

- Windows: reinstall Python with "tcl/tk and IDLE" checked.
- Linux: `sudo apt install python3-tk`, or `sudo dnf install python3-tkinter` on Fedora.
- macOS: use the python.org installer. Homebrew Python can leave tkinter out.

## Validate Tree reports problems

**File > Validate Tree** lists broken prerequisites, missing effects and bad
GFX references. Fix each one before you export into a mod, or players will see
missing icons and focuses they can never take.

An unmatched brace or quote is listed with its line. The app doesn't export the
tree until you fix it, because the game would misread every focus after it.

When a focus has a field more than once, such as `cost`, the app uses the first
one. Delete the others in the file, so that the game reads the same one.

An icon reported as not defined in the mod's `.gfx` files may be a base-game
icon. The app only reads your mod's sprite definitions, so base-game icons are
not checked.

## A file has an unmatched brace or quote

When you open a focus tree whose file has a `{`, `}` or `"` too many or too few, the app
shows the line. The tree still opens, but a focus near that line may be read wrong or be
missing.

Correct the line in a text editor and import the file again. Until then, export leaves
the file as it is, because its braces would end up in the wrong places. If you have
already edited the tree, correct the file and export: your edits go into the corrected
file.

## The Decision Maker preview is slow

Hide categories you aren't editing with the 👁 / 🚫 buttons, or click **Solo** to
show one category at a time. See [Large mods](/focus-tree-creation-tool/guides/decision-maker/#large-mods).

## The Log button is red

The **Log** button at the right of the menu bar turns red when the app catches
an error. Click it to see what happened. The full logs are in `~/.hoi4cm/`.

## Report a bug

[Open an issue](https://github.com/MillenniumDawn/focus-tree-creation-tool/issues)
with:

- The app version
- What you did, what you expected and what happened
- The text from the **Log** window, if there is any
