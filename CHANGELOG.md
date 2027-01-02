# HOI4 Content Maker — Changelog

Add entries for unreleased work under `## Unreleased`. The release pull request
promotes that section to a dated version heading — don't add version headings or bump
the version by hand. See `AGENTS.md`.

---

## Unreleased

---

## [0.4.10] — 2027-01-02

- **Load Project** rejects unrelated JSON files without replacing the open project
  or changing where **Save** writes.
- **Edit** and **Lock** in the Code tab keep what has changed in the focus since you
  opened the tab. Before, they took back a move on the canvas, a new or removed link,
  and what you had typed on the other tabs.
- The form of the selected focus follows a bulk rename and an undo. Before, your next
  click wrote the old ID back, or offsets that you had just undone.
- When you leave a tree while the script of a focus is open for editing in the Code tab,
  the first focus of the next tree no longer gets that script.
- The canvas shows a new title as soon as the form is saved, for example with `Ctrl+S`.
- On macOS, the shortcuts with `Cmd` work in every window. Before, they did nothing while
  you edited a focus, so `Cmd+S` didn't save there. `Cmd+click` adds a focus to the
  selection, and the `delete` key deletes the selected focus. Issue #713.
- The other shortcuts of the menus, such as `Ctrl+Shift+E`, also work while you edit a
  focus.
- The prerequisite picker keeps selected focuses when only the search placeholder
  appears or disappears.
- While you type in a field, `Ctrl+A` selects its text, and `Ctrl+D` does nothing.
  Before, they selected every focus of the tree or duplicated the focus. `Ctrl+O` no
  longer adds a line to the text. Issue #663.
- **Save to Mod** in the Decision Maker keeps what has changed in the files of your
  mod since you imported them, for example in a text editor or through Git. Before,
  it put every category and decision back to how it was at the import. This also
  works for a session that you restore from the autosave.
- What others add to an event, national spirit or dynamic modifier in its file while you
  have it open stays there, however often you save.
- What you type in the Decision Maker's Code tab is no longer lost. Click **Edit**, then
  **Apply Changes** or **Discard**. **Save**, **Export .txt**, **Generate**, **Close** and
  another tab or file apply your edits, too. Before, all of them dropped the edits, and so
  did every change in the form or the list. Now you can go on working there, and both
  stay. When your script has a mistake, your edit stays open and the message names the
  line.
- A decision or category keeps its name, description, chain and icon when you change its
  ID in the Code tab. This also works when you replace a prefix in the whole text.
- When you change the ID of a category, a save leaves it in its place in the categories
  file. It used to move to the end.
- Typing in the form of the Decision Maker with the Code tab open no longer stutters.
  With all decisions of Ukraine in Millennium Dawn, each pause took 0.4 seconds, and now
  it takes 0.1.
- An edit in the Decision Maker's Code tab leaves decisions in their files when several
  files have decisions of one category. The next save used to move them all to one file
  and to remove the icon and conditions of the category.
- `Ctrl+Z` in **Tree Settings** takes back what you typed in the field. Before, it took
  back the step before that, which could remove the whole tree you had just imported.
- `Ctrl+Y` in a text field repeats what you took back on Linux as well. Before, it pasted
  the clipboard into the field.
- An undo with `Ctrl+Z` in a text field no longer empties it, or brings back the script of
  the focus that was selected before.
- The selected focus stays where it belongs when its position depends on a tree that you
  load after its own. Before, the form moved it back, and the next export wrote that into
  its file.
- **Save Changes** saves an edit of a focus that has the same position as another one.
  Before, it said that the position is taken, although you hadn't changed it, and put the
  old values back into the form. When you drag such a focus away, you can also put it back.
- When you undo an import in the Decision Maker, **Save to Mod** no longer writes to
  the file of that import. Decisions from another mod, or from a file outside your
  mod, are saved to new files in the mod that is loaded.
- One missing brace or quote in an event, decision, national spirit or dynamic modifier
  no longer breaks the file it is saved to. **Save to Mod** and **Export .txt** stop,
  leave your files as they are and name the entry and the line. The same goes for an
  entry without an ID, or with a space in it. Before, the game could misread everything
  after it, a spirit could lose its modifiers, and a decisions file lost your comments.
  The Character Editor names the line, too.
- Nested conditions and effects are indented by their blocks in all wizards. National
  Spirit and Dynamic Modifier used to write them on one level, and script from the
  pickers was indented unevenly. A new spirit is lined up with the others in its file.
- What you type into the preview of National Spirit or Dynamic Modifier goes into the
  form and is saved as you typed it, comments and lines without a field included.
  **Apply Changes** does it, and so do **Save**, **Generate** and **Close**. Before, a
  dynamic modifier was saved without most of these edits, and a spirit without what you
  changed in the form after them. When your script has a mistake, your edit stays open
  and the message names the line.
- National Spirit and Dynamic Modifier show the conditions and effects of an entry as
  they are in its file. Before, comments were missing, and repeated lines were moved
  together.
- The preview of a dynamic modifier shows what its file gets. **Save** no longer asks
  for a folder when a mod is loaded.
- The modifier search in National Spirit finds what you type. Before, it searched for
  the AI value, and could put the text of the search box into that field.
- National Spirit reads and writes an AI value of 0, and one that the script calls
  `base`. A new ideas file no longer starts with the heading of the preview.
- National Spirit has the `hidden_ideas` slot, and restores a session of a spirit in a
  slot that isn't in its list.
- National Spirit shows and saves the name and description that the game shows for a
  spirit with a **Name loc key** of its own. Before, both were empty, and a new name was
  saved under a key that the game doesn't read. When other spirits have the same key,
  **Save** asks before it changes their texts.
- The name key, the picture and the tag of a new spirit follow its ID until you change
  them. Before, every new spirit had the name `TAG_my_spirit` in the game. When you change
  the ID of a spirit from your mod to make a copy, the copy has its own name and keeps the
  picture.
- Moved lines and new comments in the effects of an event option are saved. Before,
  **Save to Mod** left them out.
- Export keeps the layout of a focus when you move lines or change comments in its
  reward. Before, it wrote the whole focus anew.
- Edited conditions and effects of an imported decision keep their indentation. The
  text fields of an imported focus no longer end with an empty line, so what you add
  there gets the right indentation as well.
- **Save to Mod** in the Event Maker and the Decision Maker no longer freezes the
  window for seconds. With all events or decisions of Ukraine in Millennium Dawn
  open, it takes about 0.3 seconds instead of 2 to 3. Importing them and opening
  national spirits and dynamic modifiers is faster too.
- Saving a national spirit or a dynamic modifier that you didn't edit no longer
  removes a line break at the end of its name or description.
- **Save to Mod** in the wizards for events, decisions, national spirits and dynamic
  modifiers only writes the names, descriptions and option texts that you edited. What
  others have changed in your mod since you opened it stays. Before, a save put all of
  these texts back to how they were.
- A project that you open before its mod is exported to its own files, and so is a
  session that you restore from the autosave. Before, **Export to Mod** wrote the whole
  tree to a second file such as `05_FRA.txt`, and the mod then had every focus twice.
- Exporting a focus tree keeps what has changed in its file since you opened it, for
  example in a text editor or through Git, and only writes your edits. The same goes
  for the names and descriptions of its focuses. Before, an export put the whole tree
  and its texts back to how they were. The message after the export names the files
  that have such changes. A project remembers this too, so it counts as unsaved after
  an export.
- An export keeps the layout of the file when you rename a focus, or change the ID, the
  country or the shared focuses of the tree. Before, it wrote that focus or the whole
  file anew.
- An export leaves a position or prerequisite alone that refers to a focus of another
  loaded tree. It could take such a line for an edit and undo a change to it.
- An export no longer overwrites a focus file that can't be read, for example because
  another program has locked it.
- An export asks before it replaces a focus file that has another tree, such as the one
  of another country. Before, one click on a file in **Set Edit Targets** was enough to
  make the next export replace it without a question. The lists there now take a file on
  a double-click or `Enter`, as they say.
- The focuses of shared and joint trees show their names and descriptions, and an export
  writes the ones you edit to the localisation of your mod. Before, they were empty, and
  an export left out what you typed there. For a project from an older version, load
  the tree again to see them.
- When you change the HOI4 localisation language, an export keeps the translations that
  your mod has in that language, and only adds the texts that are missing. Before, it
  replaced them with the texts of the language you had opened the tree in. That goes for
  exports to a new file, too, and what a translator makes of a text you edited stays.
- When the name of a localisation file doesn't say its language, its header does. An
  export for German no longer writes into an English file with such a name.
- When two localisation files have the same key, an edited name or description in a
  shared or joint tree goes to the one that the game shows.
- When you export a tree to a copy in the same mod and then change a name or description
  back, the next export to the first file writes that, too.
- An option text that two events share can be edited in either of them. The title of a
  new decision can be edited again after the first save, and a title you clear is
  cleared where it stands. Before, these edits were lost or went to a second file.
- A new event option no longer gets the key of the event's description, which happened
  to the fourth one. When you give an option the key of another text of your mod, that
  text is no longer overwritten. The summary of the save lists such keys.
- Saving a new national spirit again updates it. Before, the second save left your edits
  out because the spirit was in the file already. The same goes for edits to a spirit or
  a dynamic modifier when a save has failed: the next one writes them.
- When no mod is loaded and you add a national spirit to a file you selected, its name
  goes to the localisation folder of that mod. Before, it went to a new one in `common`.
- When a file has two events with the same ID, every edit goes into the event you
  opened. The second save used to change the other one.
- A localisation text without its closing quote no longer hides the text on the
  next line, and an edit no longer overwrites that line.
- Focus trees open several times faster. **Load All Trees** reads all trees of
  Millennium Dawn in about 2 seconds instead of 8. A tree may also have any
  number of focuses now: very large ones were refused.
- Focus tree files with mistakes in them open more reliably. A missing `}` only
  affects the focus it is in, and an `id` or `relative_position_id` written twice
  no longer stops the import.
- When a focus tree file has a brace or quote too many or too few, the import names the
  line, and an export leaves the file as it is until you have corrected it. Before, one
  edit rewrote the whole file, with the braces in the wrong places.
- Export no longer turns the first `every_country` effect of a tree into its
  `country` block. This happened to trees whose `country` block is missing or
  stands below the focuses. Blocks in an effect no longer count as conditions of
  the focus either.
- Changing a country tag twice in the settings no longer keeps the first new tag
  as well, and **✕** removes a tag that you have just changed.
- The Visual Placement Editor moves the question mark of a picture it can't load
  along with it, instead of leaving one behind at every place the picture was.
- The window behind **View Focus Code** always works with the focus as it is
  now. After an undo, edits made there went nowhere. Editing there also took back
  what you had changed in the form since you opened the window, and **Discard**
  returned to the version from back then. The code keeps its colors after an edit.
- When only one number of the continuous focus position is set, an export keeps it and
  computes the other one. Before, it replaced both.
- In the settings, a country tag can't be renamed to one that is in the list already.
  That used to replace the name of the other one.
- The Linux download shows icons and other pictures again, and finishes loading a mod.
  A part of the picture library was missing in it.
- An installed copy starts with the `hoi4-content-maker` command or
  `python -m hoi4cm`, and has every interface language. Running
  `hoi4_content_maker.py` from a clone still works. Issue #180.
- The Linux download starts on Ubuntu 24.04 and Debian 13 again. Since 0.4.7 no
  window opened there, because it needed a newer system.
- Settings are saved safely when two copies of the app are open. Both used the
  same temporary file, so one could store the other's half-written settings.
- Focus, idea and event icons appear much faster, and the window no longer
  stutters while they load. Uncompressed `.dds` files, most of Millennium
  Dawn's icons, now take about 0.1 ms to read instead of 20 ms.
- Loading a large mod again is faster: about a third less for Millennium Dawn.
  The first load after this update scans the images once more.
- Draw.io import keeps accented letters in focus IDs as plain ones, so
  `Élysée` becomes `Elysee` instead of `lyse`. Words on separate lines of a
  shape no longer run together, shapes with the same label get different IDs,
  and the label becomes the focus title. The Focus ID field spells accents the
  same way instead of putting `_` in their place.
- **Add Effect** and the effect picker write every effect the way the game reads it.
  Before, about 160 of 641 had another form or don't exist in the game. For example,
  **Hidden Effect** and **Effect Tooltip** exported an empty block, **Custom Effect
  Tooltip** always the same key, and the occupation laws had names the game doesn't know.
  Effects that are in a project already are exported in the new form, too. A field that
  such an effect didn't have is empty in the **Effects** tab, so fill it in there. The tab
  also names saved values that the game has no place for. **Set Province Controller**
  still gives the province to the country you had chosen. **Set State Owner** and **Set
  State Controller** keep it, too, but the game wants them inside a state, so add that.
- The windows that insert an effect or trigger have a new layout, with the whole list on
  the left. Search for any words, or choose a category. The preview shows the script of
  what you choose and type, and it goes on a line of its own at the end of the field.
  `Enter` takes you to the fields and then inserts. Before, long lists didn't fit on the
  screen, the preview stayed at the first entry, a search without a match still inserted
  the previous one, and the script could end up in the last line of the field.
- The **modifier** field of a decision and both lists of modifiers in Dynamic Modifier
  have such a window, too. In National Spirit, the same list replaces the menus.
- A modifier that you add starts with a usual value. Before, 182 modifiers that need a
  part of 1 started with 1. For `political_power_factor`, that is +100%.
- **Add Effect** in the focus editor finds effects by any words as well, and you can type
  the value and press `Enter` right away. For other mods, no list has the effects and
  modifiers of Millennium Dawn.
- The trigger picker offers 250 conditions, and the game knows all of them. Before, 72 of
  169 didn't exist, and 45 more had the wrong form.
- The effects of Millennium Dawn match the current version of the mod. **Build (Random
  State)** and **Build in Specific State** no longer make the country pay twice.
- The modifier list no longer has names that miss a part or that the game doesn't know.
- An optional field that you leave empty is left out of the script of an effect or
  trigger. The form of an effect has more than one line for conditions and effects.
- When an effect in a project has a value that its list doesn't offer, the **Effects**
  tab shows that value. Before, it showed the first one of the list and exported the
  other.
- The picture browsers insert the name your mod gives a picture in its `.gfx`
  files. Before, they made a name up from the file, so the game showed nothing
  for most focus icons, event pictures and decision icons picked there. You can
  search by either name. A picture isn't listed when its name belongs to another
  one, because the game would show that one.
- Validation points out focus icons that no `.gfx` file declares, and export
  offers to declare them. Neither lists icons any more that your mod does
  declare, and export no longer asks the same question about base-game icons
  every time.
- New national spirits write their picture without the `GFX_idea_` prefix, which
  the game adds itself.
- Loading or unloading a shared or joint tree next to your tree no longer
  adds or removes `shared_focus` and `joint_focus` lines in your tree's file.
  Issue #597.
- Joint trees stay joint when exported. **Load All Trees** used to treat them
  as shared, and **Save All** then turned an edited `joint_focus` into a
  `shared_focus`. Files that hold both kinds, or a country tree with shared
  focuses beside it, keep each focus in its own kind of block. Issue #597.
- Focus names and descriptions kept in another localisation file, such as one
  in the `replace` folder, now show in the editor. Validation no longer calls
  them missing, and export no longer adds a made-up copy to your tree's own
  file. If you edit such a text, export updates the file that holds it.
  Issue #599.
- Editing a focus no longer trims blank lines from the end of its description
  in the localisation file.
- With a menu open, hovering **File**, **Import**, **Edit** or **Help** now
  switches to it. The arrow keys, `Enter` and `Esc` work in menus too, and a
  tip no longer covers the rows below it.
- The **File** menu is half as long: the wizards, the view options and recent
  mods are now submenus that open when you hover over them.
- Saving imported decisions and events changes only what you edited. Comments,
  layout and script the Decision Maker and Event Maker have no field for now
  stay as they were. Before, saving could turn AI weights into decision
  modifiers and drop conditional titles, repeated lines and event options'
  AI modifiers. Issues #601 and #602.
- The Decision Maker saves a category to the file that defines it, instead of
  creating a second definition. A save with no edits writes nothing. Issue #601.
- Selecting a category in the Decision Maker no longer removes its scripted GUI,
  which now has a text field for its name. Issue #601.
- If you undo an import in the Decision Maker and then save, it asks before it
  overwrites the file you had imported.
- Saving imported events updates them in the file they came from. Before, an
  event that was already in the file was skipped, so edits to it were lost.
  Issue #602.
- Editing the name or description of an imported decision, event, spirit or
  dynamic modifier changes that text where the mod defines it, instead of
  adding a second copy or skipping it. Issue #602.
- A dynamic modifier or national spirit loaded from the mod is saved back to
  its own file, with only your edits changed. Before, a dynamic modifier was
  written to a second file without its nested blocks, and edits to a spirit
  were skipped. Issue #604.
- A wizard no longer saves a new decision, event, national spirit or dynamic modifier
  with an ID that your mod has already, and names the file that has it. Before, it
  wrote a second one, for example after you had changed an ID or imported a file twice
  into the Decision Maker. A new decision category that your mod has already is left
  out, too, but its decisions are saved.
- When a file of your mod gets another name while you edit an event, national spirit or
  dynamic modifier from it, **Save** finds it. Before, it wrote a second one to a new
  file.
- Closing the app no longer loses what you have open in the Event Maker, the
  Decision Maker, National Spirit or Dynamic Modifier. All four save it every
  minute and when the app closes, and the Character Editor asks about unsaved
  changes then. Before, most of them only saved when you closed their own window.
  When a session can't be saved, the window asks before it closes.
- `Ctrl+Z` in the Character Editor stops at the text of the file that is open. Before, it
  brought back the file you had open before, and **Save** then wrote those characters
  over the open file.
- When you answer **No** to restoring the last session of a wizard, that session stays
  until you change something. Before, the empty window replaced it.
- Opening the Decision Maker again shows the window that is open already. A second one
  could replace the session of the first.
- When you close the window behind **View Focus Code**, or the app, it asks about edits
  that you have not applied yet. Before, they were gone without a question.
- The number on the **Log** button is right when two errors come shortly after each
  other, and it doesn't come back after you clear the log.
- Saving a dynamic modifier no longer declares its icon a second time when the
  mod already has it, and a new declaration names the folder the picture is
  really in. Issue #604.
- A new icon of a dynamic modifier goes into the file with the other idea icons of your
  mod, for example `interface/MD_ideas.gfx`, and the tool asks first if it finds no
  picture for it. Before, **Save** put it into `interface/ideas.gfx`, which replaces the
  file of the base game with all of its icons. If your mod has that file from the tool,
  move your icons to another file and delete it.
- Importing events no longer adds the wizard's sample event to them.
  Issue #602.
- Exporting a focus you edited changes only the lines you edited. Before, the
  whole focus was rewritten without its blank lines and in the app's layout.
- Two spaces, a comma or quotes between the search filters of a focus no longer make the
  export write the whole file anew, in the app's layout. Issue #700.
- **Lock** in the Code tab and **Apply Changes** in Focus Code name a field that a focus
  has twice, such as `cost`. Before, one of the two was lost without a message. For an
  imported focus, **Validate Tree** lists it. Two lines with search filters are joined,
  where the export used to write text that the game can't read. Issue #703.
- Dialogs open in the middle of the app instead of a corner of the screen, and
  `Escape` closes them. A dialog that blocks the app no longer gets lost behind
  it. The GFX Placement Editor, and Focus Code while you edit, keep ignoring
  `Escape`, so a stray key can't throw work away.
- The lists of events, decisions, dynamic modifiers and spirits behind
  **Browse Mod** have a search box. `Enter` opens the first match.
- Bulk Rename Prefix starts in the **To** field, and `Enter` runs the rename.
- When you give a focus another ID, by **Bulk Rename Prefix**, in the form or in the Code
  tab, the triggers, effects, log lines and comments of the loaded trees get it, too.
  Before, only the links between the focuses did, and a trigger such as
  `has_completed_focus` kept the old ID. A duplicate logs its own ID.
- After **Bulk Rename Prefix**, the app lists the lines in other files of the mod that
  still have an old ID, and **Rename** changes them, titles and descriptions included.
  After a new ID in the form, a button there does the same.
- The form and the Code tab refuse the ID of another focus. Before, both focuses had it.
- The Decision Maker shows the whole form of a targeted decision again. It
  stopped after the war warnings, so effects, map mode and AI were missing, and
  the next decision you selected was overwritten with the targeted one.
- Importing a categories file or localisation into the Decision Maker also fills
  in the category or decision that is open in the form. The form used to put its
  old values back, and saving then removed that category's icon, priority and
  triggers from the mod's file.
- Clicking the name of a decision or category in the Decision Maker's list
  selects it. Only a click beside the text did.
- The lists of the Decision Maker and Event Maker scroll to what you add, copy or
  import, and end a search that would hide it. When you clear a search, the list
  shows the entry that is open. The Decision Maker's preview scrolls along, and an
  import opens its first category.
- After you delete a decision, category or event, the next one in the list opens, also
  during a search. The Decision Maker used to go back to the first one. **Undo** there
  opens what was open before the change, where the form was often left empty.
- Clicking the entry that is open already no longer scrolls its form back to the top.
  Clicking a category in the Decision Maker's list no longer folds it. Click it again
  or click its arrow for that.
- The two war warnings of a decision each have their own tag field.
  `war_with_on_remove` had none, and a tag typed for it went into
  `war_with_on_complete`. Clearing a warning also clears its tag.
- A decision with several icons, each for a condition, shows their script in the form of
  the Decision Maker. Before, its **Icon** field was empty, and picking an icon removed
  all of them from the file. **Use one image instead** does that if you want it. The list
  and the preview show one of these icons, where they had none. The same goes for the
  icon and picture of a category.
- **Apply edits** in the Decision Maker's Code tab no longer adds a copy of the
  preview below the code, and switching between the files there keeps the syntax
  colors. The code now fills the tab, and its scrollbar scrolls it.
- Clearing a checkbox in the Decision Maker's form no longer leaves a blank gap
  where its fields were.
- Removed two hints in the Decision Maker for things it can't do: dropping image
  files on an icon field, and the **+ New Chain** button.
- The Decision Maker's Code tab opens at once, also with a big file. With the
  decisions of Millennium Dawn's Ukraine, the app froze for over a minute.
- The Decision Maker's list shows names, costs and tags as you edit them. The
  preview, Chain View and Code tab stay where you scrolled, instead of jumping
  back to the top at every click and key press.
- Two fingers on a touchpad zoom the focus tree and scroll every form, list and picture
  browser. In the Windows and macOS downloads they did nothing there.
- The mouse wheel scrolls Edit Focus, the list of focuses in **Add Prerequisite** and
  the rows you add in Settings wherever the pointer is. It did nothing over them.
- Every trigger and effect field in the Decision Maker has a button to insert
  one. The fields for missions, targets and custom costs had none.
- In the Decision Maker's preview, clicking an icon opens the decision and
  right-clicking it offers to copy the GFX key. Neither worked on an icon.
- **Undo** in the Decision Maker takes back imported localisation too, and no
  longer has steps that change nothing. **+ New Decision** works again after
  **Apply edits** and after you undo a new category.
- **Undo** in the Decision Maker goes back one edit at a time and shows you the field.
  Before, it took back all you had typed since you last clicked a button, together with
  what the button did, such as an import. **Redo** is new, also with `Ctrl+Y` and
  `Ctrl+Shift+Z`, and `Ctrl+Z` in a field takes back what you typed.
- The ID and the badges above the form of the Decision Maker follow what you type and
  tick. They used to stay as they were until you clicked the entry again.
- The Event Maker shows the modifiers of an option's AI chance, and you can edit them
  there. Changing or clearing the chance no longer deletes them, and a chance written
  with `factor` stays one. The modifiers of a mean time to happen stay too when you set
  its days or months.
- When you and someone else add an option with the same name to an event, both options
  stay in its file.
- The Event Maker's form looks like the Decision Maker's: a colored heading for
  each part, and each name above its field.
- Options named after their event, like `my_event.1.a`, get a new name when you
  change the event's ID in the Event Maker. A new option no longer gets the name
  of another one after you delete an option, and **+ New** picks an event ID your
  mod doesn't use yet.
- The Event Maker's GFX Picker always shows the picture of the event you
  selected, and whether it has the right size. It stayed on the picture you
  clicked last.
- Importing a large events file no longer freezes the Event Maker while it reads
  the file. **Browse Mod** asks about repeated events only when the file has one
  you already loaded, not when it just fires one.
- Deleting an event in the Event Maker selects the next one. After the last one
  the form is empty, instead of still showing the deleted event.
- Opening an event in the Event Maker no longer trims the end of its description.
- Descriptions of decisions, categories, national spirits and dynamic modifiers have a
  box that shows all their lines, and `Enter` adds a line break. They were in a field
  with one line, where line breaks showed as small boxes. The box of an event grows
  with its text, too, and `Tab` goes from a description to the next field.
- **Add Income** no longer skips a spirit when another one with a longer ID has an
  income already, such as `UKR_azovsteel1` for `UKR_azovsteel`.
- **Add Income** checks its fields before it writes. It refuses names with spaces and
  amounts like `5%` or `0,05`, and asks when your mod doesn't have the spirit or the
  variable. Before, any text went into the money file, which runs for every country.
- The fields of **Add Income** start empty, with the examples next to them. Before,
  **Save** wrote the examples into your mod.
- An income added with **Add Income** gets a line of its own in the tooltip. Before,
  every country saw an empty line for it. Leave the text of an income empty to get the
  usual line of Millennium Dawn.
- A long ID in the Decision Maker no longer cuts off the **Delete** button.
- An event without a picture, or an option without an AI chance, no longer gets
  an empty `picture =` or `base =` that breaks the event in the game.
- One missing brace or quote in a focus no longer breaks the exported tree. The
  export stops, leaves the file as it is and names the focus and the line, and
  **Validate Tree** lists it. Apply Changes in Focus Code names the line too.
  Before, it dropped the rest of the focus without a message.
- A tree whose file has two copies of a focus with the same ID can be exported once
  you rename or delete one of them in the app. If the two differ, the export tells
  you to correct the file first.
- A focus that you duplicate in a shared or joint tree belongs to that tree. Before, the
  copy stayed behind when you unloaded the tree, and went into the file of the next tree
  that you loaded. The number of focuses in **Loaded Trees** is up to date, too.
- When you rename, move or delete a focus, the focuses placed relative to it stay
  where the canvas shows them. Before, a rename or delete left the old ID in
  their `relative_position_id`, and in shared and joint trees a move also
  shifted them in the exported file. When you delete a focus that has **Offsets**,
  they get those too, because in the game the offsets move them as well. Focuses of the
  main tree don't get the ones for its own country from a shared or joint tree, because
  their place includes them already.
- When several offsets of a focus are for the country of a shared or joint tree, the
  canvas shows the focus moved by all of them. Before, only the first one counted.
- Renaming a focus that has no `completion_reward` no longer adds an empty one to its
  file. The hint `# add effects here` in Focus Code no longer becomes an effect when
  you apply other changes there.
- When you undo the deletion of a focus, the next export writes it to its old place in
  the file. Before, it moved to the end.
- The conditions of a focus's **Offsets** keep their indentation when you export a
  change to that focus.
- A focus between two cells of the grid, such as one with `y = 1.5`, is shown where the
  file has it, and **Edit Focus** takes such numbers. Before, it was at 0, 0, and moving
  it or a focus near it wrote that to the file. In a project from an older version, import
  the tree again to see it in its place.
- In a shared or joint tree, the **Code** tab shows the position that the file has. It had
  the place on the canvas, which includes the offset for your country, and any edit there
  wrote that to the file, so the focus moved in the game. **Duplicate** did the same to
  the copy.
- After you unload a tree, an export of the main tree keeps the position of focuses that
  are placed relative to a focus of that tree.

---

## [0.4.9] — 2026-12-24

- Keep symbolic focus costs and file-level script constants when editing and exporting a tree.
- Exporting an imported tree that has no continuous focus position no longer
  adds one, so the continuous focus panel stays where the game puts it.
  Issue #569.
- All six wizards now have a scrolling form on the left, a live preview on
  the right and one bottom bar. **Save** writes files, **Generate** copies the
  script and **Close** exits the wizard. Events no longer need an Apply step.
- The Decision Maker and Event Maker lists start at half the window height
  instead of showing about two rows, and keep the height you drag them to
  until you close the app. When you resize the window, the list keeps its
  share of the column. Issue #567.
- Additional Income now edits only the exact revenue tooltip key. Event
  scripted localisation uses the title and description keys chosen in
  the event wizard. Issues #514 and #515.
- The Decision Maker no longer shows raw text-icon codes such as `£pol_power`
  in decision names. The preview shows a small marker in their place. Issue
  #578.
- Comments written inside a focus block or the `country` block now survive
  importing and exporting a tree, and show in the focus's Code tab. Issue #546.
- Exporting an imported tree you haven't changed leaves its file exactly as it
  was, instead of rewriting it in the tool's layout. Issue #547.
- Exporting an edited tree back to its file rewrites only the focuses that
  changed and keeps the file's own layout everywhere else, so a one-focus edit
  is a small diff instead of thousands of changed lines. Issue #587.
- Localisation keys that start at the beginning of a line are now read. Trees
  whose file is written that way import with their names and descriptions, are
  not reported as missing localisation, and no longer get every key a second
  time on export. The wizards skip keys written that way too. Issue #583.
- Saving a project without a loaded mod keeps the main focus tree's relative
  export path. Issue #513.
- A saved project now keeps the `country` block of a loaded shared or joint tree
  with that tree's other details, as it does for the main tree. Older projects
  still open, and older versions can open new ones.
- A project saved after **New Tree** or a Draw.io import no longer holds script
  blocks of the tree that was open before, and importing a tree no longer keeps
  the previous tree's country name. Project fields added by a newer version
  survive opening and saving for the main tree too, as they did for loaded ones.
  Issue #164.
- Clearing a continuous focus position box now removes that value. Before, the
  old number stayed in the export.
- Loading a mod and importing a tree no longer stop you with an OK dialog. A
  short note shows in the status bar, and a dialog appears only when something
  went wrong. Hover the mod name for what the mod contains. Issues #536 and
  #540.
- Importing a tree links it to the localisation file that holds its focuses.
  Before, a shared focus from another country could link it to that country's
  file, and a file with an unusual name was never found. Issue #584.
- Exporting a tree no longer removes the spaces around a focus title you didn't
  edit. Issue #593.
- Event suggestions include IDs with dotted namespaces and skip references
  and comments. Issue #448.
- Importing events or decisions no longer freezes the window while localisation
  loads; it is read in the background. Decision import now decodes escaped quotes
  and newlines in imported names, and both importers read localisation from the
  imported file's own mod first. Issue #512.
- The Edit Focus header keeps **Apply & Close** whole, and the Dynamic
  Modifier and Additional Income wizards open wide enough to read. Additional
  Income scrolls when the screen is short. Issues #537 and #538.
- Importing a very large decisions file, or several event files in a row, no
  longer crashes the app on Linux. The Decision Maker and Event Maker now build
  only the rows on screen, so searching, showing, hiding and closing are quick
  too. Issues #570 and #566.
- The missing-icon check says that base-game icons are not checked. Issue #541.
- A sprite declared with its own name over a missing `.dds` now refreshes
  when its `.png` or `.tga` stand-in is saved, replaced or deleted, without
  reloading the mod. A stand-in hidden behind another one no longer triggers a
  refresh. Issue #455.
- Refreshing a mod now picks up a newly created external goals directory.
  Issue #454.
- Saving an image or `.gfx` file from the app no longer hides images added to
  the same folder outside the app. The next load rescans the mod's graphics
  instead of trusting a cached inventory that missed them. Issue #453.
- The project explorer switches language with the rest of the window. Issue
  #542.
- Switching the interface language no longer mixes two languages in a
  label, such as "Nouvel arbre de Fokusse" after French then German.
  Issue #568.
- **Bulk Rename** refuses an empty, unchanged or colliding prefix and says why,
  and its button shows how many IDs it will rename. Issue #543.
- New **Edit > Rename Focus Everywhere** renames a focus in the loaded trees and
  in every script and localisation file of the mod that names it, after listing
  each line it will change. Ideas, flags and events that share the ID keep
  theirs. The German, Spanish, French and Chinese text is machine translated.
  Issue #590.
- Importing a decisions file no longer gives each category the icon, priority,
  `visible` or `allowed` of its first decision. Issue #581.
- Opening or recovering a project preserves its saved focus ID prefix,
  including an intentionally blank one. Issue #431.
- Importing a tree (or undoing and redoing the import), loading a project,
  restoring an autosave, starting a new tree or clearing all now drops the old
  multi-selection, drag and pending Mutex pick, so a focus in the new tree that
  reuses an ID is never selected or linked by mistake. Issue #434.
- The New Focus Tree preview reads as a hint until you enter a tag. Issue #544.
- In a window narrower than 1000 pixels the sidebar hides itself, and comes
  back when the window is widened. Issue #545.
- Importing a large decisions file freezes the Decision Maker for less time,
  because files are now parsed in the background. A file that cannot be parsed
  no longer stops the others picked with it. Issue #564.
- Scrolling and filtering the Decision Maker list no longer runs the window's
  close handler for every row it removes. Issue #565.

- Large mods stay responsive. Loading a mod, importing a tree, undo, redo and
  saving no longer freeze the window while the project explorer refills, and
  panning or zooming a tree with every focus drawn no longer stutters. Picking
  decision icons and refreshing the graphics catalog are faster too. Issues
  #528, #529, #530 and #531.
- The graphics cache no longer stores two extra image lists that nothing read,
  so it is about 5% smaller. The first mod load after updating rescans graphics
  once. Issue #460.
- **Fit** and the zoom buttons zoom out as far as the mouse wheel, so a large
  tree fits on screen. Issue #532.
- After zooming far out on a large tree and back in, the canvas now frees the
  link lines it no longer needs once the smaller view has lasted a moment,
  instead of keeping them until the tree is reloaded. Issue #462.
- `Esc` now clears a **Select All** or Multi-Select selection, cancels Mutex
  picking and closes an open menu. The status bar shows how many focuses are
  selected. Issue #533.
- Giving a focus an icon the mod does not declare no longer breaks the canvas
  redraw when its old picture was already out of the image cache. Issue #571.
- Importing a focus tree and exporting it keeps the comments written outside
  focus blocks, such as author credits and section headers, in front of the
  focus or key they were above. Issue #534.
- Loading many focus trees at once uses about half the memory and has shorter
  pauses while it runs, because each file's parse data is released once its
  focuses are built. Issue #326.

- **Validate Tree** has a shortcut, `Ctrl+Shift+V`. **Help > Keyboard
  Shortcuts** (`Ctrl+/`) lists every shortcut, and the menus show each one,
  including the new **Edit > Redo** and **Edit > Search Focuses** items.
- Shortcuts such as `Ctrl+S`, `Ctrl+O` and `Ctrl+F` now work with Caps Lock on,
  and on macOS with `Cmd` as well as `Ctrl`.

- Changing **Settings > Language > UI language** now relabels the whole app at
  once, including open wizards, menus, tooltips and the status bar. Open trees,
  the selection and unsaved edits are kept. Before, only new windows changed and
  a dialog asked you to restart.

- Tidy the main window. One header row holds the sidebar toggle, the menus,
  the page title with its save and validation state, a new theme dropdown,
  the Settings gear and the log. One tool row above the canvas holds the
  focus tools. The hint, the cursor position and the mod summary move to the
  status bar.
- **File** holds the project, mod, validate and export, tool and view
  commands, including **Save Project** (`Ctrl+S`), **Validate Tree** and
  **Export .txt** (`Ctrl+E`), which leave the toolbar. A new
  **Import** menu holds **Focus Tree (.txt)** and **Draw.io Diagram**. Menu
  items take one line each, with their descriptions as tooltips.
- **Delete Selected** and **Clear All** move to the **Edit** menu, and the
  Sidebar and Search Focuses buttons are gone: use the header toggle or `F`
  for the sidebar, and `Ctrl+F` to search. Settings opens with `Ctrl+,`.
- Radio buttons, checkboxes, buttons and menu items no longer show a pale box
  around them on dark themes, and radio and check marks are drawn smoothly in
  the theme's colors. Dropdowns and scrollbars follow the theme too.
- The interface uses one font throughout (Segoe UI on Windows), keeping a
  monospace font for code and IDs. Character Editor has a person icon instead
  of a blank file.

- Add a user guide at
  <https://millenniumdawn.github.io/focus-tree-creation-tool/>, and open it from
  **Help > Documentation**. It covers installing, a first focus tree, the Focus
  Tree Editor and Decision Maker, exporting, shortcuts, settings and
  troubleshooting. The focus-tree pages describe the Spotlight and Edit Focus
  workflow. The German, Spanish and Chinese menu text is machine translated.
  If no browser starts, the app shows the guide's address instead.

- Revealing a source file's folder in the project explorer could fail in the
  Linux build, because the file manager inherited the build's bundled library
  path. It and the user guide link now start with the library path you had
  before the app launched.

- **File > Export to Mod** now does what its tooltip says. A tree with no file
  in the mod yet goes straight to the mod's `common/national_focus/05_TAG.txt`,
  with no save dialog, and later exports write back there. It asks before
  replacing a different file of that name, and asks you to load a mod if none
  is loaded. Before, it was a second Export .txt. Its `Ctrl+Shift+E` shortcut,
  shown in the menu but never bound, now works. The German, Spanish, French and
  Chinese text is machine translated.

- Pick a color theme: Dark Professional (still the default), Cursor Dark,
  Monokai or Nord. The theme applies right away to the canvas, focus cards,
  links, sidebar, menus, dialogs and every open wizard. Open trees, the
  selection, zoom and unsaved edits are kept, and the app remembers the choice.
  The event and decision previews keep HOI4's own colors. A few near-identical
  shades in Dark Professional now share one value. Closes #520.

- Settings is now a page instead of a pop-up window. Open it with the gear at
  the top of the left sidebar or from **Tools > Settings**. A list on the
  left jumps to Appearance, Language, Mod, Graphics, Session log and Decision
  preview, and **Back to editor** returns to the tree. Tree shortcuts such as
  Undo, Delete and the arrow keys do nothing while the page is open. The
  German, Spanish, French and Chinese text is machine translated.

- Sparse undo and redo keep the cached focus ID set when membership is unchanged.

---

## [0.4.8] — 2026-12-18

- Replace the right-hand focus form and the left focus list with a resizable
  content sidebar and a searchable project explorer. Switch between Focus Trees,
  Decisions, Events, Ideas, Dynamic Modifiers and Character Editor. Add Income
  stays with those tools when a Millennium Dawn mod is loaded, not on the canvas
  toolbar. Browse the loaded trees and their focuses, and see the mod's
  localisation, graphics and scripted-effect files. Enter on a source file
  reveals its folder. Unopened tree files under `common/national_focus` open
  through the usual import prompts, and New Focus Tree is one click.

- Click a focus to open a Spotlight with six actions: Edit Focus, Add
  Prerequisite, Add Effect, Add Child, Duplicate and Delete. Edit Focus opens the
  existing form in its own window, with Conditions and Code under Advanced
  settings. Escape, closing that window or quitting offers to discard an edit
  that cannot be applied. On Linux and macOS the Spotlight sits on a solid dark
  surface; Windows keeps color-key transparency.

- Keep Save Project, Validate, Export and the Saved and Validation status in
  view, wrap the canvas tools in narrow windows, and move the loaded trees, tree
  ID and continuous focus position into Tree Settings. The French, German,
  Spanish and Chinese strings added for this are machine translations and need
  native review.

- Opening Validate no longer switches the whole app to the clam ttk theme.

- Save to Mod now refuses an event batch that holds the same new event ID
  twice, names the repeated IDs, and leaves the event, localisation and
  scripted localisation files untouched (#439).

- Save to Mod now declares every event namespace the saved events use, once
  each. Appending to an existing file adds only the namespaces it does not
  declare yet (#440).

- Importing events now keeps each title, description and option key as written
  and fills in the text from the mod's localisation in the configured language.
  Keys with no translation stay blank instead of turning into placeholder
  text, and the localisation export skips them (#437).

- Apply edits on the decisions wizard's decisions code tab now reads the code
  the same way as importing a decisions file. Targeting, custom costs,
  inferred missions and unmodeled keys are kept, and categories keep their
  icon, picture and other metadata (#426).

- Applying scripted_loc edits in the decisions wizard now updates only the
  `defined_text` blocks in the editor. Other definitions, comments and line
  endings in the selected file are kept instead of being replaced (#422).

- The decisions wizard's Delete, Undo and Duplicate shortcuts now work only
  inside the wizard window, leave text fields to their normal editing keys,
  and no longer stay active after the window closes (#445).

- Importing a focus tree with no matching localisation file no longer keeps the
  previous tree's localisation file as the export target, so its new keys stop
  landing in the other tree's file (#474).

- Keep every focus named in a multi-focus `mutually_exclusive` block on import.
  Unknown names are kept as unresolved links. Previously the whole block was
  dropped (#489).

- Stop adding a default cost, AI weight and mission timeout to imported
  decisions that omit them. Explicit values, including zero, are kept.

- Start New Tree and Draw.io imports with a clean tree. Loaded extra trees,
  shared and joint references, country script, and the old export file
  targets no longer carry over into the new tree. Draw.io imports can now be
  undone back to the previous tree's metadata.

- Loading a different mod now clears the edit targets and event namespace
  picked for the previous mod, so Save to Mod can no longer write into the old
  mod. The targets stay if the load is cancelled or the same mod is reloaded.

- Import quoted and compact shared and joint focus references with their real
  IDs, and ignore ones that only appear inside quoted text or comments.

- Stop reading quoted text as raw focus fields on import. A string containing
  `completion_reward = {` or `available = {` no longer hides the real block
  or supplies the wrong one (#435).

- Keep an imported focus's `ai_will_do` exactly as written. Comparisons such as
  `interest_rate > 5`, comments and nested modifiers were dropped or flattened
  on export. Editing the weight in the sidebar still changes the export (#490).

- Reread a mod file when its cached scan result is damaged or has the wrong
  shape, instead of failing the mod scan.

- Redraw the canvas correctly after loading a second project that happens to
  share the first project's edit count.

- Undo and redo no longer leave a moved or edited focus missing from the
  canvas. Its card is redrawn and stays clickable at any zoom level (#432).

- Save the main and extra tree export destinations in a project relative to the
  mod folder, so reopening the project (or moving the mod) restores them
  instead of warning about unsafe paths. Destinations outside the mod are not
  saved (#430).

- Use the Tooltip Display Text you enter in the Additional Income wizard for a
  new tooltip localisation key, instead of a fixed formula. Existing keys are
  left alone.

- Stop the Additional Income wizard from adding a second definition when the
  tooltip localisation key is written as `KEY: "text"` with no version number.
  Both `KEY:` and `KEY:0` are now recognized, and the money tooltip is appended
  to once instead of duplicated (#442).

- Offer to restore the previous National Spirit and Dynamic Modifier wizard
  session when you reopen it. The wizards now save every field, text box and
  spirit modifier on close, and ignore a damaged save instead of half-filling
  the form.

- Keep spirits listed in idea suggestions and the National Spirit browser when
  an ideas file holds more than one `ideas` block or repeats a slot, such as
  after saving a spirit into a slot the file did not have yet (#449).

- Ask to save, discard or cancel before the character editor replaces or closes
  a file with unsaved changes. A cancelled or failed save keeps the file open.

- Fix the GFX placement editor so typing an x, y, width or height updates the
  preview and generated code, and dragging an item updates its fields.

- Turning off the scan cache now also stops the graphics catalog from reading or
  writing its SQLite snapshot, and the snapshot is skipped when the cache
  folder cannot be made private. Graphics scanning still works from memory (#450).

- Keep a sprite's icon when a .gfx rewrite moves its name between the focus and
  ideas icon folders. The image found on disk for that name shows again instead
  of the icon going missing until the next refresh (#456).

- Stop saving an incomplete graphics scan to the cache when a folder listing or
  file check fails once. Assets that were readable still load, and the next
  refresh rescans instead of reusing the partial inventory.

---

## [0.4.7] — 2026-12-15

- Suggest decision IDs from decision files that wrap decisions in category
  blocks, including files the decision wizard writes, instead of listing the
  category names.

- Show a failed thumbnail instead of loading forever when an image cannot be
  decoded for an unexpected reason, such as one larger than Pillow's size
  limit. Other images keep loading.

- Stop graphics browser thumbnails from leaking memory while scrolling and
  searching. Clicking and double-clicking a thumbnail work as before.

- Search the graphics browsers once after you stop typing, instead of once per
  keystroke. Fast typing no longer resets the selection and restarts thumbnail
  loading several times. Choosing a folder still updates right away.

- Keep the graphics path index when overwriting an already indexed image,
  while refreshing its stamp and dependent previews. New images and deletions
  still update path queries.

- Refresh script-ID suggestions after a successful mod save without reloading
  the mod. Replacing or removing IDs keeps definitions from other files and
  invalidates the saved file's scan cache, including in-mod file and directory
  symlinks and files contributing to several script domains.

- Build the executables with Pillow 13.0.0 and PyInstaller 6.22.3, and update the
  pinned lint, test and workflow tools to their latest releases.

---

## [0.4.6] — 2026-11-13

- Keep unrelated focus sidebar edits when a cost is non-finite, and highlight
  invalid `ai_will_do` input until it is corrected. Refresh validation borders
  when switching focuses so they match the displayed values.

---

## [0.4.5] — 2026-11-08

- Revoke recovery eligibility without waiting for a stalled filesystem rename;
  reject discarded recovery files after restart and when opened manually.

- Preserve raw focus content when imported focus IDs are quoted.

- Ignore comments and quoted braces when reading GFX sprite declarations,
  preventing disabled sprites and fields from overriding live graphics.

- Preserve mission settings and repeatable decisions when importing decisions.

- Preserve each decision’s targeting and cost modes when exporting mixed decision files.

- Read unversioned localisation keys when looking up wizard titles and descriptions.

- Separate appended wizard localisation entries when the existing file has no
  final newline, preserving its encoding and line endings.

- Stop focus-tree export before writing when an existing localisation file
  cannot be read, and report its path in the export failure.

- Validate deep prerequisite chains and cycles without exceeding Python's recursion limit.

- Preserve nested blocks in rendered scope effects and limits, including catalog
  defaults that previously exported with missing closing braces.

- Preserve comments inside imported focus reward and condition blocks
  (`completion_reward`, `available`, `cancel`, and the other raw keys)
  through parse, build, export and repeated round trips. Comments used to be
  stripped before the verbatim block capture. Keep commented war-target blocks
  braced so their comments cannot become target assignments.

- Skip repeated background validation for unchanged inputs. Coalesce edits during
  a running pass, keep detached snapshots, and refresh after localisation-file,
  graphics-catalog, or language changes. Explicit Refresh still forces a pass.

- Flag unsafe raw-effect key renames in red on the key entry until a usable
  name commits: taken, empty and `_` names, and a rename to `raw` while
  sibling fields exist, since the exporter would drop them. Dict and list
  values in raw rows are read-only so an edit cannot store a flat string
  that exports as invalid script.

- Make wizard image caches App-owned, invalidate them on mod reload, and
  release each decision window's preview cache when that window is destroyed.

- Make a pick in the Focus Icon GFX browser undoable: confirming a pick that
  changes the GFX now pushes a `change gfx` undo entry before writing, so
  Ctrl+Z reverts it and Ctrl+Y reapplies it. Save pending sidebar edits first
  so Undo reverses the GFX pick before those earlier edits. Picking the current
  value adds no GFX history entry. Refresh the canvas and focus list for flushed
  sidebar edits even when confirming the current GFX.

- Reduce blocking during changed recovery saves with compact snapshots and
  background atomic writes. Cancel older writes before manual save, document
  replacement, restore dismissal, or shutdown can leave stale recovery data.
  Keep primary recovery saves running when the sibling destination stalls.

- Import focus trees containing non-finite `ai_will_do` values (`inf`,
  `-inf`, `1e999`, `-1e999`) instead of aborting the load: the field falls
  back to the existing default of 1 in both scalar and block form, and the
  original block content is preserved for round-trips.

- Finish the UI strings left in English after language discovery: the effects
  hover hint, the edit-target menubar label, the event-picture profile line,
  and the wizard, Draw.io and Set Edit Targets file-type filters. Inline
  `tr()` defaults now match `en.json`, and the key-drift test checks that. The
  settings hint on how Millennium Dawn is detected names `00_money_system.txt`
  again in every language. The German, Spanish and Chinese strings added here
  are machine translations and need native review.
- Separate mod scan results, saved preferences, and Tk image caches. Scans
  receive frozen settings instead of sharing live UI data; image eviction
  and shutdown cleanup stay on the Tk thread.
- Report unreadable folders in the fallback focus-icon picker instead of
  failing its Tk callback.
- Remember the window size and position between launches. Every config save
  used to overwrite the stored geometry with an empty string, so it never
  restored.
- Ignore a non-text event `id` or `picture` when importing events, and report a
  failed events or localisation folder in the Save to Mod summary instead of
  raising.

- Share mod-file discovery, image enumeration, wizard localisation lookup and
  test helpers without changing file selection or export behavior.
- Add a UI language by dropping `locales/<code>.json` into the folder: the
  language list is read from the files, each naming itself in `_meta`. Wrap the
  wizard, settings, undo, canvas and validation text that bypassed `tr()`, and
  add the keys the code used but the locale files lacked. The German, Spanish and
  Chinese strings added here are machine translations and need native review. A
  test now fails when a `tr()` key is missing from `en.json` or a locale drifts.
- Record a failed sibling autosave once in the error log, including its path.
  Repeated ticks for the same failure do not add another entry.
- Draw the minimap at its requested size on first show so its dots and
  click-to-pan use a positive scale before Tk finishes laying it out.
- Keep unsaved sidebar edits when you press Ctrl+Z or Ctrl+Y. The edit becomes
  its own undo step first, so Ctrl+Y can bring it back. An untouched imported
  focus no longer adds an undo entry or clears redo when you select away from
  it, undo, or redo. That covers ids with characters outside letters, digits
  and underscores, nested, duplicate or negative `ai_will_do` values, and
  conditions, offsets or localization text with surrounding whitespace.
- Fix renaming a key on a raw effect. The full typed name is now stored as one
  undo step, the field keeps its place, and editing the value afterward writes
  the renamed key instead of adding the old one back. A name that is already
  used, empty, or starts with `_` stays pending and changes nothing. Add field
  now picks an unused `keyN` instead of overwriting one.
- Add French (Français) as an interface language. The strings are machine
  translations and need native review.
- Offer the field marshal role in the Character Editor's role list, next to
  corps commander and navy leader.
- Make the raw effect block editor, raw key rename, raw field add and the icon
  picker undoable. Typing in a raw block is one undo step, and a key release or
  icon pick that changes nothing adds no entry.

---

## [0.4.4] — 2026-10-19

- Make the test suite headless. `pytest` no longer needs a display, and a test
  that builds a Tk root fails. One smoke file builds the real App and each
  dialog in its own process (`xvfb-run -a pytest -m tk`). The package coverage
  floor now covers the non-widget modules at 91%.
- Release the Tk callbacks of focus cards that scroll out of view, change detail
  level, or are cleared, so long sessions on large trees stop leaking them.
- Write both autosave recovery files from one serialization, and skip the write
  when nothing changed since the last successful pair.
- Coalesce mouse-wheel zoom bursts into one redraw per frame while keeping each
  zoom step anchored to the pointer.
- Skip the scene debug fingerprint on normal canvas rebuilds. It is still built
  when validation is on.
- Keep conditional and repeated focus icons through project save, autosave
  restore, undo, the Code tab, and export.
- Move the National Spirit, Event, Dynamic Modifier and Decision "Save to Mod"
  logic out of the dialogs into `wizards/_saves.py`, with headless tests for
  preserved bytes, encoding, newlines and skipped duplicates. No change to what
  is written.
- Define checked host-state protocols for the canvas, effects, and mod-loading
  UI mixins, initialize app-owned canvas state before use, replace the
  mod-load validation fallback with the required typed call, and use one shared
  host fake across headless mixin tests.
- Add a Character Editor for creating and editing character files, with
  role, trait, and portrait insertion helpers. Preserve repeated role and
  portrait blocks and unknown fields through import/export.
- Add arrow-key nudging for selected focuses, Escape dismissal for key dialogs,
  and an F1 shortcut to restart the tutorial.
- Stamp pre-release build versions into the package and Windows metadata, reject
  stable tags that differ from the project version before building, and remove
  the stale version banner from the launcher.
- Confirm before unloading an extra focus tree, and make extra-tree loads and
  unloads undoable with Ctrl+Z, including their loaded-tree metadata.
- Give each focus document its own ID allocator so separate workspaces and
  imports can allocate focus IDs independently.
- Record autosave, restore-prompt, load-guard, export-flush and edit-target
  failures in the error log instead of dropping them. A failed autosave
  schedule now retries once, and a load is blocked if its discard guard raises.
- Name failed scan steps and files that could not be parsed in the Mod Loaded
  dialog and the error log. A file that cannot be parsed is not cached, so the
  next scan reports it again.
- Preserve national-spirit raw-edit titles and descriptions, including escaped
  quotes and versioned localisation keys, when saving to a mod.
- Stop decision-preview text sizing from growing without bound in withdrawn
  windows and crashing Xwayland.
- Run native Windows cache-permission tests before executable builds.
- Clear undo and redo history on New Tree, Load Project, and autosave restore.
  Ctrl+Z no longer applies an entry from the previous document to the new one.
- Replace the three copy-pasted wizard GFX browsers and the event wizard's
  inline GFX tab grid with one shared folder picker
  (`open_folder_gfx_browser`) on the virtualized thumbnail grid, so thumbnails
  use the bounded image cache. The event picture browser's enabled Select
  button now has the same dark text as the other pickers.
- Remove dead wizard and monolith code, unused locale keys, and the legacy
  `build/build.bat` and static PyInstaller spec. Share the wizard list-dialog
  helpers and the mod-scan directory walker, and lower the wizard complexity
  budgets to the new scores.
- A decision wizard save where every file fails now reports only the errors
  instead of an empty "Saved:" heading above them.
- Build the Windows/macOS/Linux executables in `ci.yml` only for pull requests
  and `v*` tags. Pushes to `main` are already built by the pre-release workflow.
- Run Linux pytest on a private display so mapped UI tests and smoke-test children
  cannot open windows on the desktop; clean up direct test roots and display processes.
- Make sidebar autosave, Code-tab apply, and typing in effect fields undoable.
  A run of keystrokes in one effect field is a single undo step. An edit that
  changes nothing adds no entry and keeps the redo trail.
- Wait for the progress modal to be mapped before taking its Tk grab, so it no
  longer fails with "grab failed: window not viewable" on a live display.
- Add Spanish (Español) as an interface language.
- Add a Cancel button to mod loading. The scan fills an isolated candidate, so a
  cancelled, failed, or superseded load leaves the loaded mod and its cached
  images in place. Adoption no longer writes the replaced scan cache on Tk.
- Move wizard undo and autosave state into headless helpers, retain prior
  autosaves on serialization failures, and add fixed wizard complexity budgets.
- Read and scan the localisation file in the validation worker instead of on the
  UI thread, and validate a detached snapshot that keeps the position index.
  Treat a localisation file removed before the worker reads it as unavailable.
- Scope the Windows-only cache DACL code by platform so the Linux mypy gate passes.
- Release cached Tk images on the Tk thread after mod-scan completion or app close.
- Point handled-error dialogs to Settings -> SESSION LOG -> Open Full Log Window
  so full tracebacks remain discoverable after the dialog is dismissed.
- Pin pre-commit hooks and local build fallbacks, and create scan-cache directories
  with private permissions, repairing existing POSIX modes and Windows DACLs.
- Prompt for a new project save destination after New Tree or a successful
  main-tree .txt/Draw.io import, preserving the previous project's JSON.
- Keep pooled ruler labels above their background chips when the pool grows,
  and retained canvas legends above recreated continuous-focus markers.
- Pin the CI lint and test toolchain, including Pillow, to hash-verified
  `dev-requirements.txt` installs.
- Preserve exactly one UTF-8 BOM when rewriting BOM-prefixed mod scripts, while
  keeping BOM-free scripts BOM-free and consistently decoding event/decision files.
- Refresh the dev docs' inventories (package map, migration status table,
  what's-left method groups, wizard line counts) to match the current tree,
  and document the modules that had no doc coverage:
  `focus_tree/validate.py`, `editor/workspace_autosave.py`,
  `ui/loaded_trees.py`, `models/sidebar_form.py`, `data/triggers.py`, and
  the `perf/` profiling harness.
- Isolate pytest's import-time user-home state from the developer's real HOME,
  preserving X11 authentication when needed.
- Preserve unknown decision-category assignments across wizard imports and saves;
  confirm overwrites for unimported paired targets.
- Track per-area performance with a repeatable harness: `python
  scripts/track_perf.py` times parsing, building, batch load, undo snapshots,
  graphics catalog scans, scene-index work, and export on deterministic synthetic
  workloads and writes a comparable JSON report (see docs/dev/performance.md).
- Canvas redraws skip per-focus item probes and unchanged line updates: tests measure 14
  probes per visible full bundle reduced to one sentinel probe per frame; unchanged
  frames make zero `coords`, `itemconfig`, or `tag_lower` calls.
- Patch the focus document's indexes in place on add, delete, link, and tree
  changes instead of rebuilding all seven, and stop Add Focus from repairing them
  first. On a 20,000-focus tree an add plus delete drops from about 42 ms to under
  0.1 ms. `touch()` still rebuilds in full.
- Skip unreadable or oversize scan files without aborting valid sibling results; failed
  reads remain retryable.
- Route project loading through a background progress modal to keep the UI responsive
  for large projects; release its modal grab when a load is cancelled or superseded.
- Validate focus fields while loading projects, dropping unknown values and rejecting
  out-of-range or duplicate focus IDs before data can be lost.
- Publish a pre-release only after the commit's CI run passes. A `gate` job in
  `pre-release.yml` waits for the run and fails unless lint, tests and build all
  succeeded, so a failing commit no longer gets a pre-release.

### Focus-tree parser

- Preserve focus IDs consistently in script and localisation; reject unsafe or
  colliding keys before export, and keep malformed country-block data from
  breaking generated mod files.
- Bound malformed nested-block rescans and let batch imports cancel a
  file without returning partial model data.

### Packaged Windows builds

**[BUGFIX] Standard builds no longer open a console window**

- Bundle locale files and all five lazy wizard modules in both PyInstaller specs.

---

## [0.4.3] — 2026-09-11

### Pre-release publishing

**[BUGFIX] The pre-release job can find the repository again**

- `pre-release.yml`'s `publish` job downloads the built binaries and never checks the
  repository out, so `gh release create` had no Git remote to infer the target
  repository from and failed with `fatal: not a git repository` before it reached the
  API. It now passes `GH_REPO`, so every push to `main` publishes its prerelease
  instead of leaving a failed run on the commit.

### Windows executable startup

- Fix Windows executable startup with Tcl/Tk 9 embedded libraries by requiring
  PyInstaller 6.22.2 or newer. Release builds now launch the frozen executable
  with `--smoke-test` to catch Tcl/Tk startup failures before publishing.

---

## [0.4.2] — 2026-09-08

### Automated pre-release and release publishing

**[ENHANCEMENT] Two publishing channels, neither run from a developer's machine**

- Every push to `main` now publishes a GitHub prerelease with the Windows, macOS and
  Linux binaries and a `SHA256SUMS.txt` (`.github/workflows/pre-release.yml`), so a fix
  is installable without waiting for the next tag. It has its own concurrency group
  with `cancel-in-progress: true` — a superseded pre-release build is worth cancelling,
  unlike a release.
- Versions follow VS Code's channel convention: stable takes the even minors and
  pre-release the odd minor directly above, with the Actions run number as the patch,
  so stable `0.4.1` gives pre-releases `0.5.<run>`. Only the Git tag carries the
  `-pre.<attempt>` suffix. A pre-release build fails loudly rather than publishing into
  the stable line if the project ever sits on an odd minor.
- Releases are now cut by merging a pull request instead of pushing a tag by hand.
  `release-pr.yml` regenerates `release/version-bump` from `origin/main` on every push,
  where `scripts/release_pr.py` promotes the changelog's `## Unreleased` section to a
  dated version heading and moves every version source to match. Merging it makes
  `tag-release.yml` push `v<version>`, which runs the full CI gate and publishes.
  A minor release skips the odd pre-release line, so `0.4.x` goes to `0.6.0`.
- `pyproject.toml` is now the single source of truth for the version, seeded to the
  last shipped tag (`0.4.1`). It had drifted to `0.1.0` while `src/hoi4cm/__init__.py`
  said `0.1.0`, `build/version_info.txt` said `2.0.0.0` and the README badge said
  `2.0` — four values, none of them the shipped one. All four are written together
  now, and a test asserts they agree, so the Windows `.exe` finally reports a truthful
  version.
- `ci.yml`'s release job skips any tag carrying `-pre.` and rejects a tag on an odd
  minor, so a pre-release can never go out as a full release.

---

## Application Modernization — Python Floor Raised to 3.14

**Minimum supported Python is now 3.14, up from 3.9.**

- `requires-python` in `pyproject.toml` bumped to `>=3.14`. CI's test matrix collapsed
  from `3.9`/`3.13` to `3.14` only, and the lint job moved off `3.12` to match.
- `black` now targets `py314` and `ruff` infers the same from `requires-python`, so both
  apply 3.14-only style — e.g. PEP 758's unparenthesized `except A, B:`. Dev-extra pins
  bumped to `black>=26.5` and `ruff>=0.16`; older releases either don't know the `py314`
  target or can't parse the resulting syntax at all.
- Dropped the last pre-3.10 shim: `_image_loader.py`'s `_QueueItem` runtime alias is a
  plain `X | Y` union now instead of `typing.Union`.
- Ruff's B905 (`zip()` without `strict=`) is live under the 3.14 target. Every existing
  `zip()` call got an explicit `strict=True` or `strict=False` after checking whether the
  two sequences are guaranteed to be the same length.

---

## Application Modernization — Bug Fixes

### Configurable HOI4 localisation export (issue #20)

**[ENHANCEMENT] Localisation writers now use the language selected in Settings**

- Focus trees and all five wizards share one explicit HOI4 language target for
  headers, directories, and filename suffixes; English remains the default.
- Localisation discovery is recursive and filters for the configured language,
  so conventional `localisation/<language>/` layouts appear in edit targets.
- The setting supports English, French, German, Spanish, Brazilian Portuguese,
  Polish, Russian, Japanese, and Simplified Chinese.

### Extra-tree unload removes connector lines (issue #80)

**[BUG FIX] Unloading a shared or joint tree now removes its connection lines**

- The focus cards disappeared correctly, but their prerequisite and mutex
  connectors remained visible at their old canvas positions for the rest of
  the session.
- Unloading now deletes the pooled connector items before resetting their
  tracking state, so the next redraw contains only connections between the
  remaining focuses.

### Minimap opens and renders (issue #81)

**[BUG FIX] Opening the minimap no longer raises `TclError` or leaves its toggle state inconsistent**

- On a Tkinter `Canvas`, the usual widget-raising aliases resolve to the
  canvas-item `tag_raise` operation, which requires an item ID. Pressing M or
  choosing Tools -> Minimap therefore failed before the minimap could render.
- The minimap now explicitly uses Tk's generic widget-raising implementation.
  Widget coverage verifies that it renders, hides, and reopens normally.

### Idea Wizard modifier list scrolls and fits the screen (issue #72)

**[BUG FIX] The Idea Wizard's modifier picker no longer overflows or closes on scroll**

- The picker was a native `OptionMenu`, whose menu cannot scroll: with a
  category holding 150+ modifiers it posted a menu taller than the screen,
  mouse-wheel events unposted it while selecting whatever was under the
  pointer, and off-screen entries were reachable only via keyboard.
- It is now a `ScrollableDropdown` (`hoi4cm.ui.widgets`): a button that posts
  a borderless popup holding a scrollable list, sized to the remaining screen
  space and flipped above the button when there is more room up there. The
  wheel scrolls, arrows move the highlight, Return commits, and Escape or
  focus loss closes without selecting.

---

## Application Modernization — Behavior Changes

The modernization rounds changed a few user-visible behaviors on purpose.
They are recorded here so they don't get "fixed" back.

### Code-tab apply replaces every editable field

**[BEHAVIOR CHANGE] Applying the Code tab now resets fields you leave out**

- The old regex patcher only rewrote the fields it recognized and left the
  rest untouched. The new apply parses the block and rewrites every editable
  field, so a field you delete from the code is reset to its parser default
  instead of silently kept. Keep a field by keeping it in the code.

### Focus-sprite scanning honors `path_goals`

**[BEHAVIOR CHANGE] Focus icons are read from your configured goals path**

- Focus-sprite discovery used to hardcode `gfx/interface/goals`. It now
  honors the `path_goals` setting, so a mod that keeps focus goal icons
  somewhere else has them found.

### Quote-aware script parsing

**[BEHAVIOR CHANGE] `#` and `{ }` inside quoted strings now parse correctly**

- Comments and braces inside a quoted value are no longer treated as real
  comments or braces, so a value like `"a # b { c }"` parses intact instead
  of getting truncated. Clausewitz has no string escapes, so a quoted value
  that ends in a backslash (e.g. `icon = "gfx\interface\"`) no longer swallows
  its closing quote and derails the rest of the file.

### Every mod-file write is atomic (issue #46)

**[BUG FIX] A failed export no longer destroys the file it was overwriting**

- Export wrote the focus `.txt` and the loc `.yml` with a plain
  `open(path, "w")`, which truncates the target before writing a byte. When an
  edit target was set, that target is your existing tracked mod file — a crash,
  a full disk, or a permission error mid-write left it truncated or empty, with
  no backup. Neither write was wrapped in error handling, so a read-only file
  aborted the export with a bare traceback, and a `.txt` that succeeded followed
  by a `.yml` that failed left the export half-applied.
- Every mod-file, localisation and project write now goes through
  `WorkspaceFiles`: temp file in the target's directory, `fsync`, then
  `os.replace`. The focus `.txt` and its loc `.yml` are written as one group —
  both files are staged and fsynced before either is swapped in, and a swap that
  fails part-way rolls the other one back. An export either fully lands or
  changes nothing.
- Failures now surface as a "Write Failed" dialog naming the file plus an entry
  in the in-app error log, instead of a traceback, and no success dialog is shown
  for an export that did not land.

**[BEHAVIOR CHANGE] Exporting into a read-only folder now fails instead of overwriting**

- An atomic write needs write permission on the target's *directory*, not just on
  the file, so a mod folder you can't write to is now reported as a clear error
  rather than silently accepting an in-place overwrite. Make the folder writable
  (or export elsewhere) — the alternative is truncating your tree and hoping.

---

## Session 5 — Shared Focus Tree Position and Viewport Fixes

### Focus Tree — `_raw_rewards` Regex Missing `shared_focus` Blocks

**[BUG FIX] `shared_focus = { }` blocks were silently skipped by the raw-block extractor**

- `_load_extra_tree` (line ~17629) and `_load_extra_tree_from_path` (line ~18341)
- The regex `r'\b(?:joint_focus|focus)\s*=\s*\{'` used a word-boundary `\b` before `focus`.
  In `shared_focus`, the preceding `_` is a word character, so `\bfocus` never matched inside it.
  As a result, `completion_reward`, `available`, `bypass`, and `cancel` blocks from all
  `shared_focus = { }` files were captured via the low-fidelity tokenizer reconstructor
  (`_blk_to_str`) instead of raw source text, causing effects and conditions to be silently dropped.
- Fixed both functions: regex changed to `r'\b(?:shared_focus|joint_focus|focus)\s*=\s*\{'`.

---

### Focus Tree — Auto-Fit Viewport Missing After Import and Extra Tree Load

**[BUG FIX] Loading any tree (main import or `+ Shared` / `+ Joint`) left the viewport unchanged, making focuses appear off-screen or "in the wrong position"**

- `_import_txt` (line ~17472), `_load_extra_tree` (line ~17896), `_load_extra_tree_from_path` (line ~18571)
- All three functions called `_redraw()` (throttled, preserves current zoom/pan) but not `_fit_all()`.
  The "Load All" batch dialog already called `_fit_all()` after loading; all other load paths did not.
  Example: NKO main tree spans x=-1 to x=50 (absolute coordinates). Its shared tree
  `korea_unified.txt` has `KOR_korea_reunified` at x=27, y=15 — correct and within NKO's range,
  but outside a default or zoomed-in viewport. Without `_fit_all()`, the canvas never re-panned
  to show the loaded focuses. Focuses appeared "in a corner" or "at the wrong position" because the
  viewport hadn't updated, even though the properties panel correctly showed X: 27 Y: 15.
  Root cause confirmed: no coordinate calculation bug exists. `_parse_blk` correctly reads the
  focus-level `x = 27`, `y = 15` even when a nested `offset = { x = 15 ... }` sub-block is present
  (nested keys never contaminate the outer scope). `_resolve_abs` chains relative positions correctly
  within-file.
- Fixed: added `self._fit_all()` call immediately after `self._redraw()` in all three functions.

---

## Session 4 — Focus Tree Fixes and Dictionary Expansion

### Focus Tree — `tag =` → `original_tag =` (all remaining locations)

**[BUG FIX] Draw.io import wizard preview code still used `tag =` instead of `original_tag =`**

- Lines ~15436, ~15668, ~14904
- The `_export()` function was already correct (`original_tag =`) but three other locations still emitted
  the wrong field: the Draw.io wizard's live preview text, the code preview pane built after import,
  and the "New Tree" dialog preview label.
- Fixed all three to use `original_tag =`, so the preview output matches actual export output exactly.

---

### Focus Tree — Import Parser Reads Country Tag from File

**[BUG FIX] Importing a `.txt` focus tree reset country tag to placeholder `"TAG"` instead of reading from file**

- `_import_txt()`, around line ~15980
- When importing an existing HOI4 focus tree file, the parser read the `focus_tree` block's `id` field
  but ignored the `country = { modifier = { original_tag = X } }` block entirely.
  The tag was inferred only from focus ID prefixes via `_detect_and_apply_tag()`, which fails for
  small trees or trees whose focus IDs don't follow the `TAG_` prefix convention.
- Fix: after calling `parse_block()` on the `focus_tree` block, extract:

  ```
  block["country"]["modifier"]["original_tag"]  (preferred)
  block["country"]["modifier"]["tag"]            (backwards compat for old exports)
  ```

  Store the result as `self._tree_country_tag`. This value is used by `_export()` as the fallback
  tag when the tree ID doesn't match the `^TAG_` pattern.
- Also: after `_detect_and_apply_tag()`, if the prefix was not auto-detected from focus names but
  `_tree_country_tag` was set from the file, populate `_default_focus_prefix` so new focuses created
  after import auto-prefix with the correct tag.

---

### EFFECT_DEFS — Missing Scope Effects

**[ADDED] `every_hostile_country` and `random_hostile_country` scope effects**

- These country scopes iterate over / pick one of all countries currently at war with the current
  country. Commonly used in war-related focus completion rewards and event effects.
- Both placed in the "Scopes" category alongside the existing `every_enemy_country` entry.

---

### MODIFIER_DEFS — Missing Building-Specific Production Speed Modifiers

**[ADDED] 18 building-specific `production_speed_X_factor` modifiers (Country category)**

- `production_speed_industrial_complex_factor` — civilian factory
- `production_speed_arms_factory_factor` — military factory
- `production_speed_dockyard_factor`
- `production_speed_infrastructure_factor`
- `production_speed_air_base_factor`
- `production_speed_bunker_factor`
- `production_speed_coastal_bunker_factor`
- `production_speed_anti_air_building_factor`
- `production_speed_radar_station_factor`
- `production_speed_rocket_site_factor`
- `production_speed_nuclear_reactor_factor`
- `production_speed_synthetic_refinery_factor`
- `production_speed_fuel_silo_factor`
- `production_speed_rail_way_factor`
- `production_speed_agriculture_district_factor` (MD-specific building)
- These are all used heavily across the mod's idea files (1000+ occurrences in 74 files)
  but were absent from MODIFIER_DEFS, so users couldn't find them via the modifier picker.

---

### MODIFIER_DEFS — Missing Resource-Specific State Modifiers

**[ADDED] 6 `local_resources_X_factor` modifiers (State category)**

- `local_resources_oil_factor`
- `local_resources_steel_factor`
- `local_resources_aluminium_factor`
- `local_resources_rubber_factor`
- `local_resources_tungsten_factor`
- `local_resources_chromium_factor`
- These state-scoped modifiers apply a multiplier to that specific resource in a state.
  Used in many spirit files (340+ occurrences) but were absent from MODIFIER_DEFS.

---

## Session 1 — Output Correctness Fixes (Focus Tree)

### Focus Tree Maker (`_export` and `_build_focus_code`)

**[BUG FIX] `tag =` → `original_tag =` in focus_tree country block**

- File line ~17655
- The country selector block was emitting `tag = TAG`, which checks the current tag (can change
  during civil wars or puppeting). Changed to `original_tag = TAG`, which checks the permanent tag.
- Without this fix the focus tree could load for the wrong nation in certain scenarios.

**[BUG FIX] `search_filters = { FOCUS_FILTER_POLITICAL }` was silently dropped on export**

- Lines ~17718–17720 (`_export`) and ~14447 (`_build_focus_code` preview)
- The condition `if sf and sf != "FOCUS_FILTER_POLITICAL"` skipped writing the filter whenever
  it was set to the default political value. All political focuses were exported with no
  `search_filters` block, breaking the in-game focus search UI.
- Fixed by removing the exclusion: `if sf:` now always writes the filter when set.

**[BUG FIX] Focus log used wrong scope and missing "executed"**

- Line ~17765 (`_export`) and ~15661 (import scaffold code path)
- Was: `log = "[GetDateText]: [Root.GetName]: focus TAG_focus_name"`
- Fixed to: `log = "[GetDateText]: [This.GetName]: focus TAG_focus_name executed"`
- `[Root.GetName]` is incorrect in focus tree scope. `[This.GetName]` refers to the country
  completing the focus. "executed" matches the convention used in all existing MD focus files.

---

## Session 1 — Output Correctness Fixes (Decision Maker)

**[BUG FIX] `complete_effect` log — lowercase "decision" and extra " complete" suffix**

- Lines ~7034 and ~7043
- Was: `log = "[GetDateText]: [Root.GetName]: decision TAG_my_dec complete"`
- Fixed to: `log = "[GetDateText]: [Root.GetName]: Decision TAG_my_dec"`
- Matches the CLAUDE.md standard (capital D, no trailing word).

**[BUG FIX] `remove_effect` log — said "decision … removed" instead of the effect identifier**

- Line ~7053
- Was: `log = "[GetDateText]: [Root.GetName]: decision TAG_my_dec removed"`
- Fixed to: `log = "[GetDateText]: [Root.GetName]: remove_effect TAG_my_dec"`
- Matches actual MD decision files (e.g. `remove_effect COM_disband_the_presidential_guard_decision`).

---

## Session 1 — Output Correctness Fixes (Event Maker)

**[BUG FIX] Event wizard always emitted an empty `immediate` block**

- Lines ~9632–9636
- Even for `is_triggered_only = yes` events with no immediate effects, the wizard wrote:
  `immediate = { log = "..." }`. This adds unnecessary log I/O overhead on every trigger
  and is non-standard in MD.
- Fixed: removed the unconditional `else` branch. `immediate` is now only written when
  the user has provided content.

**[BUG FIX] Event option log was injected even when the option had no effects**

- Line ~9644
- CLAUDE.md rule: "Log only if there are actual effects in the option."
- Was injecting a log line unconditionally into every option.
- Fixed: log injection now only runs when `opt_effects` is non-empty.

---

## Session 2 — Full Diagnostic Pass

### Effect System — `_normalize_effect_fields`

**[BUG FIX] `set_variable` import stored field under wrong key `"var_name"`**

- Lines ~10808–10815
- When importing a file containing `set_variable = { TAG_my_var = 0.05 }`, the parsed dict
  was stored as `{"var_name": "TAG_my_var", "value": "0.05"}`.
- `_render_effect` reads `g("var", ...)` (matching EFFECT_DEFS field name `"var"`), so the
  variable name was always discarded on re-export and replaced with the fallback `my_var`.
- Fixed: normalized dict now uses `{"var": ..., "value": ...}`.

**[BUG FIX] `add_to_variable` import stored fields under wrong keys `"variable"` / `"amount"`**

- Lines ~10788–10794
- Same class of bug. Imported `add_to_variable` effects always re-exported with the placeholder
  variable name `AM_my_stat_var` and default amount `0.05` regardless of actual content.
- `_render_effect` reads `g("var", ...)` and `g("value", ...)`.
- Fixed: normalized dict now uses `{"var": ..., "value": ..., "tooltip": ...}`.

---

### MD Additional Income Wizard

**[BUG FIX] `localization_key` value in scripted_localisation block was double-quoted**

- Line ~16575
- Was generating: `localization_key = "my_tooltip_key"`
- HOI4 scripted localisation expects bare (unquoted) keys for `localization_key`.
- Fixed: now generates `localization_key = my_tooltip_key`.

**[REMOVED] Dead empty fallback `text` block in scripted_loc output**

- The block `text = { trigger = { NOT = { has_idea = X } } localization_key = "" }` was
  being appended after the main text block. An empty `localization_key` is invalid in HOI4.
- Removed entirely. The `defined_text` block now only contains the active case.

**[BUG FIX] Spirit snippet used `name = "Literal String"` instead of a loc key**

- Line ~8685
- Was: `name = "Free Trade Bonus"` (inline literal, bypasses the localisation system)
- Fixed to: `name = {idea_id}` (bare localisation key reference, per CLAUDE.md convention)

**[BUG FIX] Spirit snippet missing `allowed_civil_war = { always = yes }`**

- CLAUDE.md requires this for all national ideas/spirits so the spirit persists through civil wars.
- Added as the second field in the generated spirit block (after `name`).

---

### Event Maker

**[BUG FIX] No `WM_DELETE_WINDOW` handler — all events lost silently on window close**

- The Event Maker had no close protocol and no autosave, unlike all other wizards.
- Added `_ev_save_state()` and `_ev_load_state()` backed by a temp JSON file
  (`hoi4_cm_event_autosave.json` in the system temp directory).
- `WM_DELETE_WINDOW` now calls `_ev_save_state()` before destroying the window.
- On next open, the autosave is restored automatically instead of starting blank.

---

### National Spirit Wizard

**[BUG FIX] `_save_raw` loc regex only matched obsolete `key:0 "value"` format**

- Line ~3616
- Was: `r'^\s*(\S+?):0\s+"(.*)"'` — required a `:0` version suffix that the wizard's own
  output no longer emits (current format is `key: "value"`).
- When the user edited the raw preview and saved back, loc key changes were never
  round-tripped to the form fields.
- Fixed to: `r'^\s+(\S+?)(?::\d+)?\s+"(.*)"'` — matches both `key: "value"` and `key:0 "value"`.

**[DEAD CODE] Duplicate `_edit_btn.config(...)` call on consecutive lines**

- Lines ~3601–3602
- `_edit_btn.config(text="✎ Edit", fg=TEXT_DIM, bg=BG_CARD)` appeared twice in a row with
  no code between them. The second call had no effect.
- Removed the duplicate.

---

### Dynamic Modifier Generator

**[BUG FIX] `read_existing()` used `encoding="utf-8"` instead of `"utf-8-sig"`**

- Line ~8192 inside `_save_file()`
- HOI4 `.txt` files are written with BOM (`utf-8-sig`). Reading with plain `utf-8` causes the
  BOM byte sequence (`\ufeff`) to appear in the parsed string, corrupting regex matches on the
  first line of the file (block-replacement search would fail to match a block whose ID had a
  BOM prefix).
- Fixed: default encoding changed to `"utf-8-sig"`.

All notable changes to HOI4 Content Maker are documented here.

---

## [2.0] — 2025

### Decision Maker — New Features

- Full Decision Maker wizard with three-panel layout (tree / editor / preview)
- Live HOI4-themed preview canvas rendering decisions as they appear in-game
- GFX icon picker with inline image grid browser
- Category visibility toggles — hide/show individual categories with eye buttons
- **Solo** button — isolate one category in the preview for focused editing
- **👁 All / 🚫 All** quick visibility buttons
- Country tag name mapping system (Settings → Country Tag Names)
  - Map TAG codes to display names (`SOV` → `Soviet Union`)
  - One-click "Load Vanilla Tags" presets ~45 common HOI4 country codes
- Loc token style selector (colon-style vs dot-style)
- HOI4 localisation token rendering in preview:
  - `[SOV:NameWithFlag]` → resolved country name
  - `[NKO]Korea` bare-tag syntax → resolved name
  - `§Y...§!` colour codes rendered with correct colours
  - `§2` number colour codes stripped cleanly
  - `$var$` scripted variables with leading digit stripping
- GFX icons shown in tree rows (with emoji fallback when PIL unavailable)
- Decision names in tree strip loc codes for clean display
- Import existing `.txt` decision files with full field parsing
- **Apply Edits** — edit raw code in the Code tab and sync back to the data model
- Export to decisions `.txt`, categories `.txt`, localisation `.yml`, and scripted loc `.txt`
- Undo/redo support in Decision Maker
- Autosave with session restore prompt on reopen

### Decision Maker — Bug Fixes

- Fixed `NameError: name 'h' is not defined` in `_gen_decisions_file` (orphaned cache stub removed)
- Fixed `AttributeError: 'bool' object has no attribute 'strip'` in generator functions — added `_s()` safe string coercion wrapper applied to all 84 field accesses
- Fixed Apply Edits not saving: replaced fragile filedialog monkeypatch with a direct inline parser
- Fixed autosave restore not populating the tree — rebuild now fires after data loads, not before
- Fixed category duplication on restore/apply — added `_dedup_cats()` deduplication pass
- Fixed Solo button not working when a decision (not a category) was selected
- Fixed Solo, 👁 All, 🚫 All, and eye toggle buttons calling `_build_preview()` directly instead of `_rebuild_right()`, causing active tab to not refresh
- Fixed stale editor data being written back to the model when toggling visibility
- Fixed Code tab crash (`TclError: window isn't packed`) on scrollbar pack order
- Fixed Python 3.14 forward-reference errors in `_snap_then()` / `_on_dec_win_close`

### Focus Tree Editor

- Drag-and-drop focus canvas with zoom, pan, multi-select
- Prerequisite and mutex connection drawing
- Per-focus properties panel with GFX browser
- Inline code view
- Export to `national_focus/*.txt` and localisation `.yml`

### National Spirit Wizard

- Ideas/spirit block generator with GFX browser
- Slot, modifier, trigger field support

### Dynamic Modifier Wizard

- Dynamic modifier block generator with modifier picker

### Event Maker

- Full event authoring with option builder, effect picker
- Scripted localisation support
- Live event preview
- GFX background picker

### General

- Single-file distribution (`hoi4_content_maker.py`) — no pip install required for core features
- Persistent config saved to `~/.hoi4_focus_maker.json`
- Mod folder scanner: auto-discovers sprites, focus IDs, event IDs, decision IDs, country tags
- Recent mods list
- Settings panel: GFX paths, extra GFX directories, event dimension profiles
- Window geometry saved and restored between sessions
- Splash screen on launch

---

## [1.x] — Earlier

- Initial Focus Tree Editor release
- National Spirit Wizard
- Basic event support
