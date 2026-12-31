---
title: Decision Maker
description: Author HOI4 decision categories and decisions with a live in-game style preview.
sidebar:
  order: 2
---

Select a category or decision in the tree at the upper left. Edit its
properties in the scrolling form below it and watch the preview on the right.
Drag either divider to give the tree, form or preview more room.

## Opening it

Choose **Decisions** in the content sidebar, or **File > Tools >
Decision Maker**.

## The tree panel (left)

Shows your categories and their decisions in a collapsible tree.

### Category rows

- **▼ / ▶** expands or collapses the category's decisions. So does a click on the
  category that is open in the editor.
- **GFX icon**, or 📁 if no icon is set or Pillow isn't installed.
- **Display name** from the `loc_name` field, with loc codes stripped.
- **ID**: the `cat_id` in small monospace text.
- **Count badge**: the number of decisions in the category (gold when visible,
  gray when hidden).
- **👁 / 🚫 eye button** shows or hides the category in the preview.

### Decision rows

- **GFX icon**, or 📋 as a fallback.
- **Display name** with badges for the PP cost, a targeted decision and the chain.

### Quick action buttons (above the tree)

| Button | Action |
| --- | --- |
| `Show All` | Show every category in the preview |
| `Hide All` | Hide every category from the preview |
| `Solo` | Show only the selected category and hide the rest |

**Solo** works with a category or a decision selected. With a decision, it
isolates the parent category.

### Search bar

Type to filter the tree by category ID, decision ID or display name. When you clear
the search, the tree scrolls to the entry that is open in the editor.

## The properties editor (lower left)

Click a category or decision in the tree to load it into the editor. The tree and
the open tab on the right follow your edits as you type, and scroll to an entry that
you open, add or import.

Every trigger and effect field has a button that inserts one from a list.

### Category fields

| Field | HOI4 key | Notes |
| --- | --- | --- |
| Category ID | `cat_id` | Unique script ID, for example `TAG_my_category` |
| Display Name | localization | Shown in game. Supports `§Y...§!` color codes |
| Description | localization | Optional flavor text. `Enter` adds a line break |
| Icon | `icon` | GFX key, for example `GFX_decision_category_generic` |
| Picture | `picture` | Large background image |
| Allowed | `allowed` | Trigger block: when the category exists |
| Visible | `visible` | Trigger block: when the category shows |
| Priority | `priority` | Number, default 1 |
| Visible When Empty | `visible_when_empty` | Checkbox |
| On Map Area | `on_map_area` | Map highlight block |
| Scripted GUI | `scripted_gui` | Optional GUI key |

### Decision fields

| Field | HOI4 key | Notes |
| --- | --- | --- |
| Decision ID | `dec_id` | Unique script ID |
| Display Name | localization | |
| Description | localization | |
| Icon | `icon` | GFX key |
| Allowed | `allowed` | Checked once, at game start |
| Visible | `visible` | Shows or hides the decision |
| Available | `available` | Enables or grays out the decision |
| Cost | `cost` | PP cost, default 25 |
| Days Remove | `days_remove` | Duration before it is removed |
| Days Re-Enable | `days_re_enable` | Cooldown after removal |
| Fire Only Once | `fire_only_once` | Checkbox |
| Is Mission | `is_mission` | Checkbox. Turns the decision into a timed mission |
| Complete Effect | `complete_effect` | Runs on completion |
| Remove Effect | `remove_effect` | Runs on removal |
| Cancel Effect | `cancel_effect` | Runs on cancellation |
| Modifier | `modifier` | Applies while the decision is active |
| AI Will Do | `ai_will_do` | AI weight block. Without it, the AI never takes the decision. |
| Target Array | `target_array` | For targeted decisions |
| Priority | `priority` | Display order |

### Icons with conditions

A decision can change its icon. It then has a block for each one:

```
icon = {
	key = GFX_decision_generic_operation
	trigger = { has_war = yes }
}
```

The form shows these blocks as script, in place of the field for one key. To give a
decision such icons, write the blocks in the [Code](#code) tab. A category can have an
icon and a picture like that, too, and the form shows those it has in its file.

The list and the preview show the icon without a condition, or else the first one.
**Use one image instead** replaces all of them with that one, and **Undo** brings them
back.

## The right panel

Three tabs:

### Preview

A close match of the in-game decision screen:

- Category header with picture and description
- Decision rows with icons, names and cost badges
- Color codes (`§Y`, `§R` and so on) in their colors
- Loc tokens resolved: `[SOV:NameWithFlag]` becomes `Soviet Union`

Click a decision to open it in the editor. Right-click an icon to copy its GFX
key.

### Chain View

Groups the decisions by the chain tag set in their form. Chains only exist in
this view and are not written to the mod.

### Code

The files the editor will write. They follow the form and the list.

To change the decisions yourself, select **Edit**, then **Apply Changes**, or
**Discard** to drop your edits. You can go on working in the form and the list
meanwhile, and applying keeps both. **Save**, **Export .txt**, **Generate**,
**Close** and another tab or file apply your edits, too. When your script has a
mistake, the message names the line and your edit stays open.

A decision or category keeps its name, description and icon when you change its ID
here, also when you replace a prefix in the whole text. Comments inside a decision
stay, and those between decisions don't.

You can edit `scripted_loc .txt` the same way. Your edits go straight into the
scripted localization file from **File > Set Edit Targets**, or to the clipboard
when none is set, so the editor asks before it leaves them.

## Toolbar and bottom bar

| Button | Action |
| --- | --- |
| `+ New Category` | Create an empty category |
| `+ New Decision` | Create a decision in the selected category |
| `Browse Mod` | Pick a decisions file from the loaded mod. Type to search the list |
| `Import .txt` | Import a decisions `.txt` file from your mod |
| `Import .yml loc` | Import a localization `.yml` for display names |
| `Import scripted_loc` | Import a scripted localization file |
| `Undo` | Take back your last change and go to where you made it |
| `Redo` | Bring back what you took back with `Undo` |

What you type in one field is one step for **Undo**, until you go on somewhere else
or save. `Ctrl+Z` does the same as **Undo**, and `Ctrl+Y` or `Ctrl+Shift+Z` the same
as **Redo**. While you are in the form, the keys only go through what you changed
there, so they never take back an import or a deletion.

Importing a decisions file also reads the categories it uses from
`common/decisions/categories/`. When you save, only the parts you edited change
in each file. Comments, layout and any script without a field here stay as they
were.

The bottom bar stays visible as you scroll. **Save** writes the files,
**Generate** copies both script sections to the clipboard, and **Close**
keeps an autosave. **Export .txt** and **Copy .yml** are also here.

## Country tag names

**Country Tag Names** on the Settings page maps country tags to display names. The
preview uses them to render loc tokens:

- Without a mapping: `[SOV:NameWithFlag]` renders as `SOV`.
- With `SOV` = `Soviet Union`: it renders as `Soviet Union`.

**Load Vanilla HOI4 Tags** fills in about 45 common tags.

## Working on one category

Click **Solo** to see only the selected category in the preview, and **Show All**
to see the others again. Hiding a category only changes the preview. **Save** and
the exports always include every category.

## Import and export

### Import `.txt`

Reads a HOI4 decisions file, including:

- Category blocks with every standard field
- Nested decision blocks
- `.yml` localization found in the same folder tree

An import adds to what is already open. A categories file updates the categories
with the same IDs. A decisions file adds its categories and decisions. When some of
these decisions are in the list already, it asks you first, because you can't save
while a decision is in the list twice.

### Export `.txt`

Writes two files:

- The file you name, with the categories and their decisions
- A file beside it whose name ends in `_categories`, with the fields of the
  categories

### Copy `.yml`

Copies a YAML block with the configured localization header and every `name:0`
and `desc:0` key.

### Save

Writes to your mod's `common/decisions/` and `localisation/` folders. If no
mod is loaded, choose the mod folder when prompted.

Imported categories and decisions go back to the files they came from. You can work
on those files somewhere else in the meantime, for example in a text editor: only
what you edited in the Decision Maker changes, everything else stays as it is in the
file. New categories go to the file you imported last, or to new files if there is
none. What you import from outside the mod goes to new files, too.

Your mod can have each ID only once. When a new or renamed decision has the ID of
another one, **Save** writes nothing and lists these IDs with their files. Change yours,
or delete it and import the file to edit the one that is there. A new category that your
mod has already isn't saved, but its decisions are.

Display names and descriptions work the same way: only the ones you edited change. When
your mod already has another text for the ID of a new category or decision, that text
stays, and the summary lists the ID.

A missing or extra brace or quote in a decision stops the save before anything is
written. The message names the decision and the line: correct it and save again. If the
mistake is in the file, for example after an edit in a text editor, that file stays as
it was. **Export .txt** makes the same check.

## Autosave

The Decision Maker autosaves every minute and when you close it or the app. When you
reopen it, it asks:

> An autosave was found with N categories and N decisions. Restore it?

**Yes** restores your last session. **No** starts fresh. The autosave stays until you
add or import something, so you can close the window and restore it later.
