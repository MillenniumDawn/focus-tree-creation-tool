---
title: Your first focus tree
description: Load a mod, build a small focus tree and export it.
sidebar:
  order: 2
---

This walk-through follows the in-app tutorial. Open the tutorial again any time
with **Help > Start Tutorial** or `F1`.

## 1. Load your mod

Choose **File > Load Mod** and pick your mod's root folder. The app reads your
focus icons, localization and existing content from it, and it needs the folder
to export straight into the mod. The status bar says when it is done. Hover the
mod name at its right for what was found.

## 2. Create a tree

Choose **File > New Tree** (`Ctrl+N`). Enter the country tag (for example `JAP`)
and country name. The app fills in the tree ID and focus prefix for you.

## 3. Add focuses

Click **+ Focus** in the toolbar, or right-click an empty cell on the canvas.
Drag a focus to move it. It snaps to the grid and won't drop on a taken cell.

To get around the canvas:

- Pan with a middle-button drag or `Ctrl` + drag.
- Zoom with the mouse wheel, or with two fingers on a touchpad.
- Press `0` to fit every focus on screen.

## 4. Describe each focus

Click a focus to open its **Spotlight**: six actions around the focus. Choose
**Edit Focus** to set its Focus ID, name, description, cost and icon. Changes
apply when you close the editor.

## 5. Connect the path

Select the later focus, click **Prereq** in the toolbar, then pick the focus that
must be completed first. Use **Mutex** when taking one focus should lock out
another. Arrows on the canvas show the result.

## 6. Add rewards and conditions

Use **Add Effect** in the Spotlight for completion rewards. In Edit Focus,
**Advanced settings** shows the Conditions tab (availability, bypass and cancel
rules) and the Code tab, where you can read or edit the script.

## 7. Validate

Run **File > Validate Tree**. Fix every broken prerequisite, missing effect and
bad icon reference it reports before you write files into a mod.

## 8. Export and save

- **File > Export to Mod** (`Ctrl+Shift+E`) writes the tree and its
  localization into the loaded mod's `common/national_focus` folder.
- **File > Export .txt** (`Ctrl+E`) does the same but asks where to save a new
  tree.
- **File > Save Project** (`Ctrl+S`) saves the editable project `.json`, so you
  can reopen the canvas later. Export does not replace this.

See [Exporting to your mod](/focus-tree-creation-tool/guides/exporting/) for
where each file goes.

Next, read the full [Focus Tree Editor guide](/focus-tree-creation-tool/guides/focus-tree-editor/).
