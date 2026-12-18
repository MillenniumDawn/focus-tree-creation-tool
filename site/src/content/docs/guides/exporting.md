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
- **File > Export .txt** (`Ctrl+E`, or **Export** in the toolbar) asks where to
  save. It suggests `05_TAG.txt`.

Localization goes to the tree's existing `.yml` file when the app knows it.
Otherwise it goes to `localisation/<language>/TAG_focus_l_<language>.yml` in the
mod. Export adds missing keys and leaves existing ones alone.

**Save All** in Tree Settings exports every loaded tree, including shared and
joint trees.

Export is not a save. **File > Save Project** (`Ctrl+S`) keeps the editable
project `.json`, so you can reopen the canvas later.

## Other tools

Use **Save to Mod** where a tool offers it to write straight into the loaded mod.
Otherwise use the tool's **Export** or **Copy** buttons and place the output
yourself. **Tools > Set Edit Targets** picks which existing ideas and events
files new content is appended to.

## Localization language

Choose the HOI4 localization language in
[Settings](/focus-tree-creation-tool/reference/settings/). It sets the `.yml`
header, folder and file name. English is the default.
