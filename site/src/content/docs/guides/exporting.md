---
title: Exporting to your mod
description: Which files each tool writes and where they go.
sidebar:
  order: 4
---

Each tool writes script into the usual HOI4 folders:

```
your_mod/
├── common/
│   ├── national_focus/        ← Focus Tree Editor
│   ├── decisions/             ← Decision Maker
│   │   └── categories/        ← Decision Maker
│   ├── ideas/                 ← National Spirit Builder
│   └── dynamic_modifiers/     ← Dynamic Modifier
├── events/                    ← Event Maker
└── localisation/
    └── <language>/            ← every tool, in the configured language
```

## Focus trees

Both export commands write the main tree. If it came from a file in the loaded
mod, both write back to that file. They differ for a new tree:

- **File > Export to Mod** (`Ctrl+Shift+E`) writes it to
  `common/national_focus/05_TAG.txt` in the loaded mod, with no file dialog.
  If that file already exists, it asks before replacing it. Later exports write
  back to the same file. With no mod loaded, it asks you to load one.
- **File > Export .txt** (`Ctrl+E`) asks where to save. It suggests
  `05_TAG.txt`.

Writing back to an existing file keeps its own layout. Export rewrites only
the lines you changed, takes out the ones you deleted and adds new ones after
the focus before them. Blank lines, comments and formatting everywhere else stay
as they were, so the change reads as a small diff in git. An unedited tree is
not written at all.

Localization goes to the `.yml` file that already has the texts of the tree. If your
mod has none, it goes to `localisation/<language>/TAG_focus_l_<language>.yml`. For a
shared or joint tree, the name of its own file takes the place of `TAG_focus`. Export
adds missing keys and updates the names and descriptions you edited.

**Save All** in Tree Settings exports every loaded tree, including shared and
joint trees.

Text that another localisation file of the mod already holds, such as one in
the `replace` folder, stays there. If you edit it, export updates that file.

Export is not a save. **File > Save Project** (`Ctrl+S`) keeps the editable
project `.json`, so you can reopen the canvas later. You can open it before or
after its mod: once the mod is loaded, **Export to Mod** writes to the tree's own
files again.

### When a file changes while the tree is open

You or someone else can edit the tree's file or its localization while the tree
is open, for example in a text editor or through Git. Export writes only what you
edited in the app and keeps those changes. If a value has changed in both places,
the one from the app is written.

The message after the export names the files that have such changes. The tree in
the app doesn't show them until you import the file again.

If the file has a mistake that makes this impossible, such as the same focus ID
twice, export leaves it alone and says so. It never writes to a file with an
[unmatched brace or quote](/focus-tree-creation-tool/reference/troubleshooting/#a-file-has-an-unmatched-brace-or-quote).

A project remembers what the files held at your last import or export, for the file
you imported and the last three others you exported to. That is why the project counts
as unsaved after an export: save it then as well. A project from an older version of
the app doesn't have this yet, so its first export writes every difference between the
tree and the file.

Such a project can also have a focus at the wrong place, if its position in the file has a
decimal, such as `y = 1.5`. Export keeps that position as long as you don't move the
focus. Import the tree again to see it where it belongs.

## Other tools

Use **Save** in the bottom bar to write files, or **Generate** to copy the
script without writing files. Events and Decisions also offer **Export .txt**
and **Copy .yml**.

**File > Set Edit Targets** picks the files that new ideas, events and texts are
added to, and the file that both export commands write the focus tree to. Type a path,
use **Browse**, or double-click a file in the list. If the file you pick for the focus
tree has another tree in it, export asks before it replaces that one.

## Localization language

Choose the HOI4 localization language in
[Settings](/focus-tree-creation-tool/reference/settings/). It sets the `.yml`
header, folder and file name. English is the default.

Open trees keep the texts of the language you opened them in. When you change the
language, export keeps the translations your mod has in the new one. It only adds the
texts that are missing there and writes the ones you edited in the app.
