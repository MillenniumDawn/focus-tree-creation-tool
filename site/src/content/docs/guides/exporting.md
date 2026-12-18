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

**File > Export .txt** (`Ctrl+E`) and **File > Export to Mod** both export the
main tree:

- If the tree came from a file in the loaded mod, export writes back to that file.
- Otherwise the app asks where to save. It suggests `05_TAG.txt`.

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
