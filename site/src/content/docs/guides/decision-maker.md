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

- **▼ / ▶** expands or collapses the category's decisions.
- **GFX icon**, or 📁 if no icon is set or Pillow isn't installed.
- **Display name** from the `loc_name` field, with loc codes stripped.
- **ID**: the `cat_id` in small monospace text.
- **Count badge**: the number of decisions in the category (gold when visible,
  gray when hidden).
- **👁 / 🚫 eye button** toggles the category in the preview and in exports.

### Decision rows

- **GFX icon**, or 📋 as a fallback.
- **Display name** with a PP cost badge.

### Quick action buttons (above the tree)

| Button | Action |
| --- | --- |
| `👁 All` | Show every category in the preview |
| `🚫 All` | Hide every category from the preview |
| `Solo` | Show only the selected category and hide the rest |

**Solo** works with a category or a decision selected. With a decision, it
isolates the parent category.

### Search bar

Type to filter the tree by category ID, decision ID or display name.

## The properties editor (lower left)

Click a category or decision in the tree to load it into the editor.

### Category fields

| Field | HOI4 key | Notes |
| --- | --- | --- |
| Category ID | `cat_id` | Unique script ID, for example `TAG_my_category` |
| Display Name | localization | Shown in game. Supports `§Y...§!` color codes |
| Description | localization | Optional flavor text |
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

## The right panel

Three tabs:

### Preview

A close match of the in-game decision screen:

- Category header with picture and description
- Decision rows with icons, names and cost badges
- Color codes (`§Y`, `§R` and so on) in their colors
- Loc tokens resolved: `[SOV:NameWithFlag]` becomes `Soviet Union`

### Chain View

Groups the decisions by the chain tag set in their form. Chains only exist in
this view and are not written to the mod.

### Code

The raw Paradox script the editor will write. Edit it here and click **Apply
Edits** to sync it back. The parser re-imports every category and decision from
the text.

## Toolbar and bottom bar

| Button | Action |
| --- | --- |
| `+ New Category` | Create an empty category |
| `+ New Decision` | Create a decision in the selected category |
| `Browse Mod` | Pick a decisions file from the loaded mod. Type to search the list |
| `Import .txt` | Import a decisions `.txt` file from your mod |
| `Import .yml loc` | Import a localization `.yml` for display names |
| `Import scripted_loc` | Import a scripted localization file |
| `Undo` | Step back through your changes |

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

## Large mods

The preview slows down with many categories. Work on one at a time:

1. Click **Solo** to hide everything but the selected category.
2. Edit the form below the tree. The preview renders only that category.
3. Click **👁 All** to see everything again.

Hidden categories are **left out** of the decisions and categories `.txt`
exports, so half-done work doesn't ship by accident. They **are** included in
localization exports, so you never lose `.yml` keys.

## Import and export

### Import `.txt`

Reads a HOI4 decisions file, including:

- Category blocks with every standard field
- Nested decision blocks
- `.yml` localization found in the same folder tree

Imports merge into the current session. A category with a matching ID is
updated, not duplicated.

### Export `.txt`

Writes two files:

- `TAG_decisions.txt`: categories with their decision blocks
- `TAG_categories.txt`: category metadata only

### Copy `.yml`

Copies a YAML block with the configured localization header and every `name:0`
and `desc:0` key.

### Save

Writes to your mod's `common/decisions/` and `localisation/` folders. If no
mod is loaded, choose the mod folder when prompted.

## Autosave

The Decision Maker autosaves every minute and when you close it. When you
reopen it, it asks:

> An autosave was found with N categories and N decisions. Restore it?

**Yes** restores your last session. **No** starts fresh and keeps the autosave
file, so you can reopen and restore it later.
