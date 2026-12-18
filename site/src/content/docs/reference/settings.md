---
title: Settings
description: What each setting in Tools > Settings does.
sidebar:
  order: 2
---

Open **Tools > Settings**. Click **Save & Close** to keep your changes. The app
saves them to `~/.hoi4_focus_maker.json`.

| Setting | What it does |
| --- | --- |
| UI language | English, German, Spanish, French or Simplified Chinese. Restart the app to refresh all text. |
| Mod load path | The mod folder to load. Overrides the detected one. |
| HOI4 localization | The language for localization headers, folders, file names and discovery |
| GFX paths | Where to look for focus icons (`gfx/interface/goals/`), idea pictures (`gfx/interface/ideas/`) and event pictures (`gfx/event_pictures/`), relative to the mod root |
| Extra GFX directories | More folders to scan for sprites, as absolute paths |
| Country tag names | Maps tags to display names for the Decision Maker preview. **Load Vanilla HOI4 Tags** fills in common ones. |
| Localization token style | Colon style `[SOV:NameWithFlag]` or dot style `[SOV.GetName]` in the Decision Maker preview |
| Event picture dimension profiles | Event image sizes for mods that don't use vanilla dimensions |
| Mod detection | Shows whether the loaded mod is Millennium Dawn. **Force MD ON** and **Force MD OFF** override it. |

Some path changes take effect only after you reload the mod.

The Settings window also has the session log. **Open Full Log Window** shows
every error caught this session.
