---
title: Settings
description: The Settings page, including the color theme.
sidebar:
  order: 2
---

Open **Settings** with the gear at the right end of the header row, from
**File > Settings...**, or with `Ctrl+,`. The page takes the place of the
canvas. The list on its left jumps to each section.
**Back to editor**, or any other sidebar entry, returns to your tree.

Most changes save as you make them, to `~/.hoi4_focus_maker.json`.
When you close the app, it also keeps the size and place of its window there. The next
start opens the window the same way, moved or made smaller if it doesn't fit the screen.

## Appearance

Pick a color theme here, or from the theme dropdown in the header row:

| Theme | Notes |
| --- | --- |
| Dark Professional | The default |
| Cursor Dark | Neutral grays with soft blue accents |
| Monokai | Warm dark background with bright accents |
| Nord | Cool blue-gray palette |

The theme applies right away. Your open trees, the selection, zoom and any
unsaved edits stay as they are, and the app remembers the choice next time.
Pick **Dark Professional** to go back to the default.

The event and decision previews keep HOI4's own colors in every theme.

## Other settings

| Setting | What it does |
| --- | --- |
| UI language | English, German, Spanish, French or Simplified Chinese. Applies right away; open trees and unsaved edits are kept. |
| HOI4 localization | The language for localization headers, folders, file names and discovery |
| Mod detection | Shows whether the loaded mod is Millennium Dawn. **Force MD ON** and **Force MD OFF** override it. |
| Mod load path | The mod folder to load. Overrides the detected one. |
| GFX paths | Where to look for focus icons (`gfx/interface/goals/`), idea pictures (`gfx/interface/ideas/`) and event pictures (`gfx/event_pictures/`), relative to the mod root |
| Event picture dimension profiles | Event image sizes for mods that don't use vanilla dimensions |
| Extra GFX directories | More folders to scan for sprites, as absolute paths |
| Country tag names | Maps tags to display names for the Decision Maker preview. **Load Vanilla HOI4 Tags** fills in common ones. |
| Localization token style | Colon style `[SOV:NameWithFlag]` or dot style `[SOV.GetName]` in the Decision Maker preview |

Some path changes take effect only after you reload the mod.

The **Session log** section lists errors caught this session. **Open Full Log
Window** shows each one in full.
