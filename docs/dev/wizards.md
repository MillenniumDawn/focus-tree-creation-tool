# Wizards

`src/hoi4cm/wizards/` holds the modal builder dialogs. Each has one
`open_*_wizard(app)` function, which its menu command imports when it runs.

| Wizard | Entry point | Purpose |
| --- | --- | --- |
| Decision | `open_decision_wizard(app)` | Build a decision or decision category |
| Event | `open_event_wizard(app)` | Build a HOI4 event |
| National Spirit | `open_national_spirit_wizard(app)` | Build a national spirit / idea |
| Dynamic Modifier | `open_dyn_mod_wizard(app)` | Build a dynamic modifier |
| Additional Income | `open_additional_income_wizard(app)` | Build an MD additional-income entry |
| Character | `open_character_wizard(app)` | Create or edit `common/characters` script |

The Character Editor uses `character_codec.py`, a pure ordered script codec.
It retains repeated keys in their original order, including multiple role and
portrait blocks, and leaves unrecognized assignments in place. The dialog
reuses `app.index.character_ids` from the common/characters scanner, offers role,
trait, and portrait insertion helpers, and saves through
`notifying_workspace_files`. Its script editor remains available for
version-specific character fields the UI does not model.

## Parts of a wizard

`wizards/decision/` and `wizards/event/` are the pattern for a large wizard: one
class per part of the window, not one function for all of it.

- `window.py` has `DecisionWizard` or `EventWizard`, with the records, the
  selection, autosave and the record list. The other parts reach the records
  through it.
- `form.py`, `preview.py` and `files.py` each build one part. So do the decision
  wizard's `code_tab.py` and the event wizard's `pictures.py`, the GFX Picker.
  `chain_view.py` and `images.py` belong to the decision preview.
- `records.py`, `decision/edited_code.py` and `decision/loc_text.py` hold the rules
  without Tk. Most tests are for these.

An edit in the form goes to the record at once. In the decision wizard, any other
change starts with `wizard.snapshot()`, which saves the form and adds an undo
step, and ends with `wizard.refresh()`, which shows the records anew, or with
`wizard.open_new()` for a record it added. `refresh` drops what the form showed, so
the old value of a field can't overwrite what an import or undo set. The event wizard
has no undo. Its `select` saves the form and builds it again for another event.

`decision/history.py` holds the undo steps, without Tk as well. An edit in the form is a
step, too: a `RecordFields` with a `history` calls its `before_edit` with the keys of
the fields that change. Edits of the same fields in a row are one step, until an edit
elsewhere, a button, a save or an undo ends it. Undo and Redo open the record and go to
the field, so a new kind of field has to pass its widget to `add_widget`. That also
binds the keys, which stop at the step of a button. A `tk.Text` has its own undo, which
goes first.

## Shared layout

Use `WizardLayout` in `_layout.py` for every authoring wizard. Put fields in
`layout.form` and the live preview in `layout.preview`. The divider resizes
both panes. Pass a properties heading to put a record list above the form, as in
Event and Decision, and start that list with `record_list_head`, its title and
search box. Use `on_text_change` for multiline fields so paste and picker
insertions also refresh the preview.

`FieldRows` in `_fields.py` adds the form's fields. `entry`, `text`, `script`,
`toggle`, `choice`, `radio`, `options` and `image` each add a row for one key of a
record, and a `RecordFields` writes every edit to that record. `part` holds the
rows that depend on another field and builds them again when it changes. `card`
puts rows in a bordered box. It can take the fields of another record, as for each
option of an event. Use `text` for every description, because most have several lines.
A wizard that keeps its values in variables gets the same box from `text_field`.

A wizard for one record shows its output in an `EditablePreview`. The user can edit the
script of the record there, and **Apply Changes**, Save, Generate and Close each put
the edit into the form. When the script is broken, the edit stays open, and `apply`
returns False. The output is what the form writes, so don't keep a text that the user
typed next to it.

The Decision Maker's Code tab is an `EditablePreview` of a whole file. The user can go on
working in the form and the list during an edit, so `_take_decisions` merges the edit with
what has changed since it began. Call `code.leave()` before something replaces the text,
and `code.apply()` before you use the records, for example to save or export them. Both
return False when the edit has to stay open. `apply_decisions_code` in `edited_code.py`
reads the text back. It finds the old record of each decision and category, because the
text has no names, chains or category fields. A decision with a new ID is the one that is
gone from the same place, if more than half of its script is still there, or if the same
part of the ID has changed in other decisions as well.

Record lists and previews that show one entry per mod record use
`VirtualBlockList` from `ui/block_list.py`: the Decision Maker's record list,
Preview and Chain View, and the Event Maker's event list. Each entry is a
`Block` with a function that builds its widget, and only the entries on screen
are built. Give a block the record's ID as its `key`, so that `see(key)` can scroll
to it. `scrolling_form` is for forms with a fixed number of fields.

Add header buttons before calling `layout.actions` so they wrap on short rows.
It keeps Save, Generate and Close below both panes. Save calls
its file writer. Generate takes a renderer and copies the returned script
without writing files. Close and the window manager run the same callback.
The Character preview doubles as its script editor. New identity fields only
replace an untouched template, never an open file or manual edits.

`layout.actions` also marks the window with `mark_work_window` from `ui/dialogs.py`.
When the app closes, `close_work_windows` closes these windows the way their own Close
does, and the app stays open when one of them does. Pass `may_stay=True` for a window
that asks or can refuse to close. Those come first, so that a Cancel there leaves the
other windows open.

## Sessions

`Autosave` in `_session.py` keeps what is open in the Event Maker, the Decision Maker,
National Spirit and Dynamic Modifier in a JSON file under `~/.hoi4cm/autosave/`. It takes
a function that returns the content, writes it every minute when it has changed, and its
`close` saves before it closes the window. When that fails, it asks whether to close it
anyway. The content a window opens with counts as saved. So when the user declines to
restore the last session, it stays in the file until something changes. `read_session`
reads it back.

## `_shared.py`

State that used to be plain module-level globals in the monolith's
Tk-handling block, and helpers for dialogs:

- `WizardImageCaches`: the image caches one App instance owns (#349 moved
  the mod state the same way). The decision wizard registers each window's
  preview dict through `register_window_cache` and releases it with
  `release_window_cache` when the window is destroyed, so closed windows stop
  keeping PhotoImages alive and repeated opens do not grow any retained
  registry. `clear()` invalidates everything on mod reload while keeping
  open windows' registrations. The monolith owns one instance as
  `App.wiz_img_caches`; `ui/mod_loading.py` and the lifecycle-clear path
  call `wiz_img_caches.clear()` instead of reaching into wizard modules.
- `notifying_workspace_files(index, mod_root, on_written=None)`: the
  `WorkspaceFiles` factory the wizards save through. UI callers pass
  `app.note_mod_file_written` to update the catalog, evict stale Tk images,
  and refresh visible canvas icons (see `architecture.md`'s "Writing mod files").
- `svar_get(var, default)`: safe variable read — coerces to `str` and
  returns `default` when the variable is missing or its read raises.
- `make_scrolled_listbox(parent, **options)` and
  `pack_action_footer(dlg, action_text, action_command)`: the themed listbox
  and the action-plus-Cancel footer every "browse mod files" dialog uses.
- `format_save_summary(saved, warnings, errs)`: the "Saved to Mod" message
  body, no Tk.

The spirit, event and dynamic-modifier wizards' picture and icon browse
buttons open `ui/gfx_browser.py`'s `open_folder_gfx_browser`, each passing
its own folder list and key prefix. The decision wizard uses
`open_universal_gfx_browser`.

Pulling these into one module keeps the wizards free of cross-wizard
coupling (no wizard imports another wizard's globals directly) while
still giving the App a single invalidation point.

## Lists and pickers

`SearchList(parent, rows, on_pick)` in `_search_list.py` is a search box over a list,
for picking from a mod's files. `open_search_dialog` puts it in a dialog of its own. Open
every dialog with `setup_dialog` from `ui/dialogs.py`, which centers it and lets `Escape`
close it.

`EntryList` is the same for the effects, triggers and modifiers in `data/`, with a menu
of their categories. `matching_entries` in `data/entries.py` searches them, there and in
the focus editor's **Add Effect** window. The modifiers have another format, which
`modifier_entries` turns into that of the other two.

`_pickers.py` puts an `EntryList` next to the fields of the chosen entry and its script:

- `open_effect_picker`, `open_trigger_picker` and `open_modifier_picker` insert the
  script into the text box they get. `on_insert` is called after that. A field from
  `FieldRows` needs none, since it notices the change itself.
- `picker_button` makes the button that opens one of them.
- `EntryForm` in `ui/entry_form.py` shows the fields of an entry. The focus editor uses
  it, too.
- `write_statement` in `script/statements.py` writes the script, no Tk.
- `insert_script` puts it on a new line at the end of the box, indented like the lines
  there.

## Wizard complexity ratchet

`tests/test_wizard_complexity.py` runs Ruff C901 over only `src/hoi4cm/wizards/`.
The fixed function-level budgets record the 9 findings at the 10-point
threshold (45 when the ratchet was added); lowering a score is allowed, but growth
past a recorded score or a newly complex function fails. Do not regenerate the
budget to make a failure green. When an extraction lowers a score, lower its
budget in the same change so the gain cannot regrow. An empty result fails too,
so suppressing C901 or moving the wizard path cannot bypass the check. Ruff's
normal project rule set remains unchanged outside this targeted wizard test.

## The generators module

`_generators.py` holds the script/loc renderers that used to live inside
the `open_*_wizard` closures. Each wizard now resolves only its Tk-widget
knobs (StringVar/Text reads) and delegates to a module-level pure function
there, so the rendering logic is testable headlessly (see `testing.md`):

- event: `render_event_txt`, `generate_events_txt`, `generate_event_loc_yml`,
  `build_event_scripted_loc_blocks` (takes event records so emitted stubs use
  the same custom or default keys as script and YAML output)
- decision: `generate_decision_block`, `generate_decisions_file`,
  `generate_decision_categories_file`, `generate_decision_scripted_loc`,
  `generate_decision_loc_yml`
- national spirit: `build_national_spirit_output`
- dynamic modifier: `parse_dyn_mod_lines`, `build_dyn_mod_output`. The definition in
  the output is the `render_dyn_mod_block` that a save writes
- additional income: `build_income_output` includes the optional spirit snippet.
  The preview and the money file writer both use `build_income_blocks`, and
  `income_tooltip` for the text of the income in the tooltip

These are the extraction target the original "Tests are still owed" note
pointed at. They have dedicated headless tests under
`tests/test_wizard_generators_*.py`, and CI enforces a 95% floor on
`hoi4cm.wizards._generators` (see `pyproject.toml`'s `[tool.coverage]` and
`.github/workflows/ci.yml`). New script/loc generation should go into
`_generators.py` with a test, not back into the closures.

An imported decision, category or event is not written from its fields alone,
because the forms model only part of what a block can hold. The import stores
the block as written plus what the generator rendered for it unedited
(`imported_source`). On save, `keep_source` hands both and the new rendering to
`script/merge.py`, which changes only the statements that differ. A new field
in a generator needs nothing extra, unless it shows only part of a block, as the
days of an event do with `mean_time_to_happen`. Name such a block in
`_EVENT_NESTED_BLOCKS`, or an edit replaces all of it. A field for one value also
replaces every statement with its key when it is edited, so it must not stand for
several: the icons of a decision that have conditions are one script, `icon_script`.
A record without a source renders in full.

The dynamic modifier and national spirit forms hold one record each, so they
keep that source as a session value. `_loaded.py` builds it on load, applies it
to the preview and updates the record in the file it came from on save. The save
hands back the source for the next one (`on_saved`). A renamed record is saved as
a new one with the same script.

The texts of a national spirit belong to its `name` key, not to its ID, and in Millennium
Dawn many spirits share one key. `_spirit_names.py` finds the others before a save changes
their texts, and gives the fields that come from the ID of a new spirit.

`_readers.py` is the reverse of the generators for these two. `read_spirit` and
`read_modifier` give the values of the form for a script, whether it comes from the mod
or from the preview. What the user typed there becomes the `edit` of the source, with
what the generator renders for the new values, so comments, layout and statements
without a field stay. When the form has changed during the edit, `read_edit` merges
both. A generator that writes a new field needs it in its reader, too, or an edit in the
preview doesn't reach that field.

Each generator carries a golden test that asserts the whole rendered block,
not just that a field appears somewhere in it. Field order is load-bearing
in a few places (`icon` sits between `allowed` and `visible`; the blank
line before an event's `immediate` block matches the MD file convention),
and substring assertions can't see any of it. Add fields to the golden when
you add them to a generator.

Tests are still owed for the rest of the wizard logic (id/name validation,
gfx lookups, dialog state wiring). Those are Tk-coupled: testing them means
exercising the non-Tk logic separately from the dialog construction itself.
The script/loc generators, which carry the loc-export and mod-file writing
risk the extraction was meant to de-risk, are now covered.

## The saves module

`_saves.py` holds what Save writes for four wizards. It imports no Tk. Each wizard's
save closure reads its widgets, resolves the target paths, asks any
overwrite question, then calls one function with plain values:

- national spirit: `save_spirit`
- event: `save_events`
- dynamic modifier: `save_dyn_mod`
- decision: `save_decisions`

The functions take the index, config, edit-target owner, and an optional
write callback explicitly. A test supplies a fresh `ModIndex`, `AppConfig`,
a plain edit-target object, and a `tmp_path` tree.
`tests/test_wizard_saves.py` pins what
matters for user data: an existing file keeps its bytes, its encoding (one
BOM) and its newline style; an unreadable or missing selected file is reported
and left alone.

One open brace makes the game misread every record after it. So each save first passes
its records to `check_records`, and an unmatched brace or quote, or an ID the game can't
read, refuses the whole save before anything is written. The two "Export .txt" buttons
call it, too. Give it script only: a quote in a name is fine in a localisation file, but
counts as unmatched there.

A mod can define each ID only once. So a save looks for new and renamed IDs in the whole
mod with `find_definitions` in `mod/definitions.py`. It reads the script files each time,
because others can have changed them since `ModIndex` did. This takes up to 20 ms for one
ID on Millennium Dawn. What a save does with an ID that is taken:

- A spirit or modifier isn't saved at all, so its texts don't end up in the mod either.
- Events with taken IDs are left out together with their texts. The others are saved.
- The Decision Maker saves nothing. It writes several files at once, so
  `find_second_definitions` compares how often they define each ID before and after the
  save. Two decisions can swap their IDs, and an ID that the mod had twice already stops
  no save.
- A new category is left out, and its decisions are saved.

A record that was loaded from the mod is saved to the file that has it now, which is
another one when somebody has renamed the file.

A script file can change while a wizard is open, in a text editor or through Git. So a
save reads the file again and puts only the user's edits into it:
`merge_versions(current, loaded, edited)` in `script/merge.py` is a three-way merge of
one script. `loaded` is the script when the wizard last read or saved it, and `edited`
is the same script now. After a save, `loaded` is what the wizard wrote, not what the
file has: the form doesn't show what others have added, so the next edit would remove
it. When both sides have added a statement with the same key, a
field of a record is the same one and takes the value of the wizard. Effects and triggers
are all kept, because a block can have several with one key: `_SCRIPTS` in `merge.py`
lists the blocks that hold them. An event, a spirit or a modifier keeps `loaded` in its
source.
The Decision Maker saves whole files, so `DecisionFiles` in `decision/records.py` keeps
what was rendered for each file it has read or written. Undo steps and the autosave
contain it, too:

- An undo step shares the text with the window. The file has an edit that was saved and
  then undone, so the next save has to take it back.
- A category of a known file that the window no longer has was deleted by the user, so
  the save deletes it from the file, except for decisions that others have added to it.
  An autosave from an older version has no files, and then nothing is deleted.
- An undo step from before the first save of a new file gets that file, because it is in
  the mod now (`keep_saved`).
- New categories go to the file that was read last. Files outside the mod that is loaded
  don't count, neither for new categories nor for those that came from them.

`tests/test_decision_saving.py` opens the window's class without widgets and changes the
files between its steps.

`save_decisions` takes a renderer for each file and calls it inside its error handling,
so a file that can't be rendered is reported and the others are still written. A file
that would come out unchanged is not written. Events that were imported carry the file
they came from in their `source` (`tie_event`), so `save_events` updates them there and
appends only new ones. New save logic goes here with a test, not back into a closure.
The character save is still in its dialog. Add Income writes the money files with
`_apply_md_additional_income` in `ui/mod_loading.py`. `_income.py` checks its fields
first, and finds the place for the income in each file. It compares whole names there,
because the ID of one spirit is often part of another one.

### Names, descriptions and option texts

`_texts.py` saves them the same way for all four wizards. A record remembers its *known
texts*: the localisation keys and texts that the mod had when the wizard last read or
saved it. An event has them in `known_texts`, a spirit or modifier in its source, and
`DecisionFiles` has those of categories and decisions. `TextChanges.add` compares them
with the texts now, and `save_texts` writes only what is different:

- An edited text replaces the definition that the game uses. That is the first one, and
  the files in a `replace` folder come before the others.
- A new key is added to the selected localisation file, or else to the one named after
  the record. When the mod has another text for the key, that text stays and the summary
  lists the key.
- The known texts can be missing: an autosave of an older version has none, and the user
  can pick `.yml` files that differ from those in the mod. Then a text counts as edited if
  no definition in the mod has it.
- After an error nothing is noted as saved, so the next save writes the same texts.

A save looks for all of its keys in one pass (`find_loc_definitions`). It runs on the Tk
thread, so don't read every localisation file a second time.

## Dialog interaction coverage

`tests/test_tk_smoke.py` checks the split, live updates, bottom bar, Generate
and Close in all six wizards. `tests/test_character_unsaved.py` checks the
Character buffer guard. `tests/test_wizard_saves.py` checks file writes
headlessly. Manual checks still include Decision "Export .txt" and code-apply
rollback, and overwrite prompts.

Two behaviors the removed dialog tests used to pin, kept here as design notes.
The wizard and focus hydration share `focus_tree.loc.parse_loc_values` instead
of separate decoding rules. Code that only needs to know which keys a file
defines uses `loc_keys` from `script/loc_lines.py`. Both match a key with
`LOC_KEY`, with or without indentation, because HOI4 reads both (#583). Don't
write another key regex. Preview text uses Tk's normal packing and word
wrapping; deriving its requested character width from the parent's pixel width
caused a growth loop in withdrawn windows.
