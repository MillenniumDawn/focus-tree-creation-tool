---
title: Other tools
description: National spirits, dynamic modifiers, events and the other builders.
sidebar:
  order: 3
---

Open a wizard from the content sidebar or **File > Tools**.
Scroll through the form on the left and check the live preview on the right.
Drag the divider to resize the panes. The bottom bar stays in view:

- **Save** writes the files. Some tools ask you to choose a mod folder. A missing or
  extra brace or quote stops it before anything is written, and the message names the
  line.
- **Generate** copies the script to the clipboard without writing files.
- **Close** works like closing the window, including any unsaved changes prompt. So does
  closing the app.

The National Spirit Builder, Dynamic Modifier and Event Maker keep what you have open,
every minute and when you close them. The Event Maker shows it again the next time, the
other two ask first.

Your mod can have each ID only once. When a new spirit, modifier or event has the ID of
another one, these three don't save it. The message names the file that has the other
one: open that one to edit it, or give yours another ID.

Fields for conditions, effects and modifiers have a button that opens a picker. Search
for any words, or narrow the list down to a category. Then fill in what the entry needs
and check its script in the preview. `Enter` takes you from the search to the fields,
and from there it inserts the script on a new line at the end of the field.

## National Spirit Builder

Builds `ideas = { ... }` blocks for country national spirits and advisors.

- Fields for slot, picture, and allowed and cancel triggers
- A list of all modifiers. The one you add starts with a usual value
- GFX Browser for the idea picture
- Generates the ideas script and its localization
- **Browse Existing** opens a spirit of your mod. **Save** puts your edits into its file

**Name loc key**, **Picture GFX** and the tag in **allowed** follow the ID of a new spirit
until you change them. To copy a spirit of your mod, open it and change its ID. The copy
gets its own name and keeps the picture.

The game reads the name of a spirit from its name loc key and the
description from the same key with `_desc`, so spirits with one key share their texts.
**Save** lists those spirits and asks before it changes the texts for all of them. To give
your spirit its own, enter another key.

To change the script yourself, select **Edit** above the preview, then **Apply
Changes**. The form shows your changes, and **Save** writes them as you typed them,
with comments and lines that have no field. **Discard** drops them.

## Dynamic Modifier

Builds the entries of `common/dynamic_modifiers`, with pickers for the modifiers
that get their value from a variable and for those with a fixed value, and with a
snippet for the focus that changes them. **Browse Mod** opens one of your mod, and
**Edit** above the preview works as in the National Spirit Builder.

**Save** adds an icon that your mod doesn't have yet to the file with your other idea
icons, for example `interface/MD_ideas.gfx`. It asks first when it can't find the
picture. Choose **No** if the icon belongs to the base game.

## Event Maker

Select an event above the form. The preview updates as you type, without
an Apply step. Use **Export .txt** or **Copy .yml** in the bottom bar to get
script and localization separately.

**Save** updates imported events in the file they came from and changes only
what you edited, including their localization. New events are added to the end
of the events file. When your mod already has another text for the name of a new
option, that text stays, and the summary lists the name.

- Country events and news events
- Option builder: add options, each with its own effects, AI chance and the modifiers
  of that chance. Options named after the event, like `my_event.1.a`, get a new name
  when you change its ID
- Pickers that insert triggers and effects
- Live preview styled like the in-game event window
- **GFX Picker** tab with your mod's event pictures. It warns when a picture has the
  wrong size for the type of event

## Character Editor

Enter a country tag and character ID to preview a new character, or use
**Open file**. You can edit the script directly on the right. Place the cursor
where you want to insert a role, portrait or trait. Once you edit the script
or open a file, changing the ID field won't replace the script. Use **New**
to start over.

## Add Income (Millennium Dawn)

Available in Millennium Dawn mode. It gives every country with a certain spirit
an income each week, and adds a line for it to the tooltip of the additional
income.

- **Amount / Multiplier** is a number like `0.05` or the name of a variable. A fixed
  amount is in billions of dollars a week.
- Leave **Tooltip Display Text** empty for the usual line of the mod, for example
  `$+0.050 from Free Trade Bonus`.

Review the rate calculation and tooltip on the right before you save. **Save**
checks the fields and updates the money system files. It asks first when your mod
doesn't have the spirit or the variable. If you choose **Also generate spirit code
snippet**, Save also copies the snippet for you to paste into your ideas file.

See [Exporting to your mod](/focus-tree-creation-tool/guides/exporting/) for
where each tool's files go.
