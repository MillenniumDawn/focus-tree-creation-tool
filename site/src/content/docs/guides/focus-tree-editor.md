---
title: Focus Tree Editor
description: Build national focus trees on the canvas, edit each focus and connect the path.
sidebar:
  order: 1
---

The Focus Tree Editor is the main screen. It has five parts:

- **Header row** at the top. The sidebar toggle, the **File**, **Import**,
  **Edit** and **Help** menus, the page you are on with its save and
  validation state, then the theme dropdown, the Settings gear and the log.
  With one menu open, hover over another to switch to it. **Tools**, **View**
  and **Recent Mods** in the File menu open to the side.
- **Content sidebar** on the left. Switch between Focus Trees, Decisions,
  Events, Ideas, Dynamic Modifiers and Character Editor, and browse your
  project. Hide or restore it with the toggle at the left of the header, or
  `F`. In a window narrower than 1000 pixels it hides itself, and it comes back
  when the window is wider again.
- **Toolbar** above the canvas. The focus tools, **Tree Settings**, zoom and
  **Multi**. Save, validate and export are in the **File** menu.
- **Canvas** in the middle, where you place and connect focuses.
- **Status bar** at the bottom. The tree, focus count, selection, zoom, cursor
  position, the latest hint and the loaded mod. Hover the mod name for its
  counts and edit targets.

## Canvas controls

| Action | Input |
| --- | --- |
| Add a focus | Right-click an empty cell, or **+ Focus** |
| Select a focus and open its Spotlight | Left-click the focus |
| Move a focus | Drag it. It moves by whole cells and skips taken ones. |
| Add or remove from a multi-selection | `Ctrl` + click, or turn on **Multi** |
| Deselect | Click empty canvas |
| Pan | Middle-button drag, or `Ctrl` + drag |
| Zoom | Mouse wheel, two fingers on a touchpad, or the **-** and **+** buttons |
| Fit every focus on screen | `0`, or **Fit** |

See [Keyboard shortcuts](/focus-tree-creation-tool/reference/keyboard-shortcuts/) for the rest.

## Focus Spotlight

Click a focus to open its Spotlight. It offers six actions:

| Action | What it does |
| --- | --- |
| Edit Focus | Opens the focus editor window |
| Add Prerequisite | Picks the focus or focuses that must come first |
| Add Effect | Opens the effect picker for the completion reward |
| Add Child | Adds a focus in the next free cell below, with this one as its prerequisite |
| Duplicate | Copies the focus |
| Delete | Removes the focus |

**Focus Actions** in the toolbar, `Shift+F10` or the `Menu` key opens the
Spotlight for the selected focus. `Escape` closes it.

## Edit Focus

Edit Focus opens the focus in its own window. **Apply & Close**, `Escape` and
the window's close button all apply your changes. If a field is invalid, the
app asks whether to discard the edit or keep editing.

### Properties

| Field | HOI4 key | Notes |
| --- | --- | --- |
| Focus ID | `id` | Unique, for example `TAG_my_focus` |
| Localized Name | localization | The name shown in game |
| Description | localization | The focus tooltip |
| Cost | `cost` | `1` is 7 days |
| Icon GFX name | `icon` | A sprite key. **Browse GFX** opens the picker. |
| X, Y | `x`, `y` | Grid position. With a decimal, such as `1.5`, the focus stands between two cells. |

The Properties tab also lists **Prerequisites**, **Mutually exclusive** links
and **Offsets** (conditional position shifts).

### Effects

The completion reward. **+ Add Effect** opens a list of all effects, where you
can search for any words. Fill in the fields of an effect and press `Enter` to
add it. Effects imported from an existing file that the app has no form for are
kept verbatim and stay editable as raw HOI4 script.

### Advanced settings

**Advanced settings** reveals two more tabs:

- **Conditions**: availability, bypass and cancel triggers, search filters, and
  the flags `available_if_capitulated`, `cancel_if_invalid` and
  `continue_if_invalid`.
- **Code**: the focus as HOI4 script. It follows what you do in the form and on the
  canvas. Press **Edit** to change it directly, and **Lock** to put your changes into
  the focus. What you change elsewhere in the meantime stays. Use this for any block
  without its own field, such as `ai_will_do`. **View Focus Code** in the Properties
  tab opens the same script in a window that can stay open while you work on. In a shared
  or joint tree, `x` and `y` are those in the file. The canvas also adds the offset for
  the country of your main tree.

## Connecting focuses

### Prerequisites

1. Select the later focus.
2. Click **Prereq** in the toolbar, or **Add Prerequisite** in the Spotlight.
3. Pick the focus or focuses that must be completed first.
4. Choose **Add as OR Group** (any one is enough) or **Add as AND Group** (each
   one is required).

Arrows on the canvas show the path.

### Mutually exclusive

1. Select a focus.
2. Click **Mutex** in the toolbar.
3. Click the focus it should lock out. A line shows the link.

While it waits, the toolbar button reads **Cancel Mutex**. Click it, or click
the first focus again, to stop without linking.

## Picking an icon

**Browse GFX** opens the GFX Browser. It lists sprites from your mod's
`gfx/interface/goals/` folder and any extra folders set in
[Settings](/focus-tree-creation-tool/reference/settings/). Filter by name, then
click a sprite to use it. It reads `.png`, `.tga` and `.dds` files.

The picked name is the one your mod's `.gfx` files declare for that picture. A
picture none of them declares gets the name `GFX_focus_` plus its file name, and
the export offers to declare it for you. When another picture has that name
already, the browser leaves this one out. Rename its file to use it.

## More than one tree

**Tree Settings** in the toolbar shows the tree ID, the continuous focus
position, and the loaded trees. An imported tree whose file has no continuous
focus position exports without one until you set it here. A new tree gets one
below its lowest focus.

- **+ Shared** loads a `shared_focus` tree. Its focuses show an amber `[S]` badge.
- **+ Joint** loads a `joint_focus` tree. Its focuses show a purple `[J]` badge.
- **Load All** scans the mod's `national_focus` folder and loads the trees you check.
- **Save All** exports every loaded tree at once.

The names and descriptions of all these focuses come from the localization of your mod,
in the language chosen in [Settings](/focus-tree-creation-tool/reference/settings/).

The project explorer in the sidebar also lists unopened tree files from
`common/national_focus`. Double-click one, or press `Enter`, to open it.

## Importing

- **Import > Focus Tree (.txt)** reads an existing HOI4 focus tree. Fields the app has no
  form for are kept, so an import and export round-trip doesn't drop them.
- **Import > Draw.io Diagram** turns a Draw.io diagram into focuses and
  prerequisite arrows. Each shape's label becomes the focus title and, without
  its accents, the focus ID.

## Tips

- **Edit > Bulk Rename Prefix** swaps a prefix across every focus ID, and wherever
  the loaded trees name these focuses: in links, triggers, effects, log lines and
  comments. It refuses an empty new prefix and a rename that would give two
  focuses the same ID. If other files of the loaded mod have the old IDs, a window
  then lists these lines, and **Rename** changes them as well.
- A new ID in the form or the Code tab changes the loaded trees in the same way.
  While other files of the mod can still have the old ID, the form shows a
  **Rename Focus Everywhere** button.
- **Edit > Rename Focus Everywhere** renames the selected focus in the loaded
  trees and in the `common`, `events`, `history` and localisation files of the
  loaded mod. **Find Uses** lists each line that changes before you press
  **Rename**. An idea, flag or event with the same ID keeps it, and the focus
  then gets its own copy of the title and description. It refuses an ID the mod
  already uses.

  **Rename** writes the mod files at once, so export the loaded trees right
  after. Undo only puts the loaded trees back. Use version control to undo the
  other files.
- `Ctrl+F` jumps to the sidebar search, which finds a focus by ID or name.
  **Reveal Selected** centers the canvas on the selected focus.
- **Edit > Delete Selected** and **Edit > Clear All** remove the selection or
  every focus. Clear All asks first.
- The undo history keeps 60 steps. Loading or unloading an extra tree is one
  step. Unloading asks first, and `Ctrl+Z` brings back the tree and its focuses.
  What you type in a field of **Tree Settings** is one step, too.
