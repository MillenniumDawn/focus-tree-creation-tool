"""Dynamic Modifier builder wizard."""

import os
import tkinter as tk
from functools import partial
from tkinter import filedialog, messagebox

from hoi4cm.core import (
    autosave_path,
    read_existing_file,
    read_file_with_encoding,
    tr,
)
from hoi4cm.mod import glob_script_paths, lookup_localisation
from hoi4cm.script.syntax import parse_script
from hoi4cm.ui import (
    open_folder_gfx_browser,
    report_error,
    theme,
)
from hoi4cm.ui.dialogs import setup_dialog
from hoi4cm.ui.widgets import grab_when_visible
from hoi4cm.wizards._fields import text_field
from hoi4cm.wizards._generators import (
    build_dyn_mod_output,
    dyn_mod_fields,
    name_and_desc,
)
from hoi4cm.wizards._graphics import browser_folders, collect_image_pairs
from hoi4cm.wizards._layout import (
    EditablePreview,
    WizardLayout,
    button,
    on_text_change,
    preview_header,
    script_preview,
)
from hoi4cm.wizards._loaded import (
    apply_source,
    definition,
    edited_source,
    make_source,
)
from hoi4cm.wizards._pickers import open_trigger_picker, picker_button
from hoi4cm.wizards._readers import (
    keep_tooltips,
    read_edit,
    read_modifier,
    record_script,
)
from hoi4cm.wizards._saves import save_dyn_mod
from hoi4cm.wizards._search_list import SearchList
from hoi4cm.wizards._session import (
    Autosave,
    SessionSchema,
    apply_session,
    choose_restore,
    load_session,
    snapshot_session,
)
from hoi4cm.wizards._shared import (
    pack_action_footer,
    svar_get,
    text_get,
)

DYN_MOD_SCOPES = ("country", "state", "unit_leader")

DYN_MOD_SESSION_SCHEMA = SessionSchema(
    scalar_keys=("mod_id", "scope", "icon", "loc_name", "loc_desc"),
    text_keys=("enable", "mods", "const"),
    optional_keys=("source",),
)


def collect_dyn_mod_state(svars, text_widgets):
    """Collect dynamic-modifier form state into kwargs for ``build_dyn_mod_output``."""
    scope = svar_get(svars.get("scope") if isinstance(svars, dict) else None, "country")
    if not scope.strip():
        scope = "country"
    return {
        "mod_id": svar_get(svars.get("mod_id") if isinstance(svars, dict) else None),
        "scope": scope,
        "icon": svar_get(svars.get("icon") if isinstance(svars, dict) else None),
        "enable": text_get(
            text_widgets.get("enable") if isinstance(text_widgets, dict) else None
        ),
        "mods_raw": text_get(
            text_widgets.get("mods") if isinstance(text_widgets, dict) else None
        ),
        "const": text_get(
            text_widgets.get("const") if isinstance(text_widgets, dict) else None
        ),
        "loc_name": svar_get(
            svars.get("loc_name") if isinstance(svars, dict) else None
        ),
        "loc_desc": svar_get(
            svars.get("loc_desc") if isinstance(svars, dict) else None
        ),
    }


def _ask_if_icon_is_new(win, icon, file, picture):
    """The app knows the icons of the mod, but not those of the base game."""
    return messagebox.askyesno(
        tr("dynamic_modifier.dialog.new_icon.title", "New Icon?"),
        tr(
            "dynamic_modifier.dialog.new_icon.body",
            "Your mod has no icon named {icon}.\n\n"
            "Add it to {file} as a new icon? Its picture then belongs in {picture}.\n\n"
            "Choose No if it is an icon of the base game.",
            icon=icon,
            file=file,
            picture=picture,
        ),
        parent=win,
    )


def _show_save_summary(win, mod_root, results, errors):
    """Tell the user what a save wrote, and what is left for them to do."""
    if errors:
        report_error(
            "\n".join(errors),
            parent=win,
            title=tr(
                "dynamic_modifier.dialog.generation_errors.title",
                "Errors during file generation",
            ),
        )
    if not results:
        return

    lines = [
        tr("dynamic_modifier.summary.mod_root", "Mod root: {path}", path=mod_root)
        + "\n"
    ]
    for rel, action, note in results:
        note_str = f"  ({note})" if note else ""
        lines.append(f"  [{action}]  {rel}{note_str}")
    lines += [
        "",
        tr("dynamic_modifier.summary.next_steps", "Next steps:"),
        tr(
            "dynamic_modifier.summary.step_copy_snippet",
            "  1. Copy snippet from _focus_snippets/ into your focus .txt",
        ),
        tr(
            "dynamic_modifier.summary.step_add_effect",
            "  2. Add add_dynamic_modifier effect to activate the modifier",
        ),
        tr(
            "dynamic_modifier.summary.step_add_icon",
            "  3. Add icon .dds to gfx/interface/ideas/ if needed",
        ),
        tr(
            "dynamic_modifier.summary.step_restart",
            "  4. Restart HOI4 (dynamic modifiers require full restart)",
        ),
    ]
    messagebox.showinfo(
        (
            tr("dynamic_modifier.dialog.done.title", "Done")
            if not errors
            else tr(
                "dynamic_modifier.dialog.done_with_errors.title",
                "Done (with errors)",
            )
        ),
        "\n".join(lines),
        parent=win,
    )


def open_dyn_mod_wizard(app):
    """Wizard to create a HOI4 dynamic modifier .txt file."""
    win = tk.Toplevel(app)
    win.title(tr("wizard.dynamic_modifier.title", "Dynamic Modifier Generator"))
    layout = WizardLayout(
        win, tr("wizard.dynamic_modifier.header", "DYNAMIC MODIFIER GENERATOR")
    )
    grab_when_visible(win)
    _dm_autosave_p = autosave_path("dyn_mod.json")

    def _dynmod_close():
        if preview.apply():
            autosave.close()

    # The fields, filled once the form is built
    _dm_svars: dict[str, tk.StringVar] = {}
    _dm_texts: dict[str, tk.Text] = {}
    _session = partial(snapshot_session, _dm_svars, _dm_texts)
    v_source = tk.StringVar()  # the script a loaded or edited modifier came from

    # ── Output and edits to it ───────────────────────────────
    def _modifier_id():
        return v_id.get().strip() or "TAG_my_dynamic_modifier"

    def _state():
        return collect_dyn_mod_state(_dm_svars, _dm_texts)

    def _form_output():
        return build_dyn_mod_output(
            **_state(), loc_language=app.app_config.loc_language
        )

    def _output():
        return apply_source(v_source.get(), _form_output(), _modifier_id())

    def _modifier_script():
        return record_script(v_source.get(), _form_output(), _modifier_id())

    def _fill_form(values):
        """Show the values of a modifier. What isn't in ``values`` stays as it is."""
        session = {**_session(), **values}
        apply_session(session, _dm_svars, _dm_texts)

    def _take_edit(shown, typed):
        script, values = read_edit(read_modifier, shown, typed, _modifier_script())
        if "mods" in values:
            values["mods"] = keep_tooltips(values["mods"], _state()["mods_raw"])
        _fill_form(values)
        v_source.set(
            edited_source(v_source.get(), script, _form_output(), _modifier_id())
        )

    frm = layout.form
    preview = EditablePreview(
        preview_header(layout.preview),
        script_preview(layout.preview),
        output=_output,
        script=_modifier_script,
        take=_take_edit,
    )

    def lbl(text, fg=theme.TEXT_DIM, bold=False):
        tk.Label(
            frm,
            text=text,
            bg=theme.BG_PANEL,
            fg=fg,
            font=(theme.UI_FONT, 9, "bold" if bold else "normal"),
            anchor="w",
            justify="left",
        ).pack(fill="x", padx=12, pady=(6, 0))

    def entry(var):
        e = tk.Entry(
            frm,
            textvariable=var,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        e.pack(fill="x", padx=12, pady=2, ipady=4)
        return e

    def sep():
        tk.Frame(frm, bg=theme.BORDER_G, height=1).pack(fill="x", padx=8, pady=6)

    # ── Core fields ──────────────────────────────────────────
    lbl(
        tr(
            "dynamic_modifier.field.modifier_id",
            "MODIFIER ID  (must match add_dynamic_modifier = { modifier = ... })",
        ),
        bold=True,
    )
    v_id = tk.StringVar(value="TAG_my_dynamic_modifier")
    entry(v_id)

    lbl(tr("dynamic_modifier.field.scope", "Scope:  country | state | unit_leader"))
    v_scope = tk.StringVar(value="country")
    om_scope = tk.OptionMenu(frm, v_scope, *DYN_MOD_SCOPES)
    om_scope.config(
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        activebackground=theme.BORDER_G,
        font=(theme.UI_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        anchor="w",
    )
    om_scope["menu"].config(
        bg=theme.BG_CARD, fg=theme.TEXT, activebackground=theme.BORDER_G
    )
    om_scope.pack(fill="x", padx=12, pady=2)

    lbl(
        tr(
            "dynamic_modifier.field.icon_gfx",
            "Icon GFX  (optional - shows in national spirits list if set)",
        )
    )
    v_icon = tk.StringVar(value="")
    _icon_row = tk.Frame(frm, bg=theme.BG_PANEL)
    _icon_row.pack(fill="x", padx=12, pady=2)
    tk.Entry(
        _icon_row,
        textvariable=v_icon,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(side="left", fill="x", expand=True, ipady=4)

    def _open_dynmod_gfx_browser():
        mod_root = app.index.root or ""
        ideas_path = app.app_config.path_ideas_gfx or ""
        ideas_root = os.path.join(mod_root, ideas_path) if app.index.loaded else None
        catalog = (
            app.index.graphics_catalog
            if ideas_root and os.path.isdir(ideas_root)
            else None
        )
        if not app.index.loaded or not ideas_root or not os.path.isdir(ideas_root):
            folder = filedialog.askdirectory(
                title=tr(
                    "filedialog.select_idea_gfx_folder_hint",
                    "Select idea GFX folder (gfx/interface/ideas)",
                )
            )
            if not folder:
                return
            ideas_root = folder
            catalog = None
        folders = browser_folders(ideas_root, "[ideas root]", catalog=catalog)
        if not folders:
            messagebox.showinfo(
                tr("dialog.no_folders.title", "No Folders"),
                tr(
                    "dialog.no_ideas_gfx_folders",
                    "No image files or subfolders found in the ideas GFX path.",
                ),
                parent=win,
            )
            return
        open_folder_gfx_browser(
            win,
            title=tr(
                "gfx.browser.ideas_dynamic_title",
                "GFX Browser  -  Ideas / Dynamic Modifier",
            ),
            folders=folders,
            collect_pairs=lambda folder_path, search: collect_image_pairs(
                folder_path, "GFX_idea_", search=search.strip(), catalog=catalog
            ),
            on_select=v_icon.set,
            label_prefixes=("GFX_idea_", "GFX_focus_"),
            image_size=(80, 70),
            preserve_aspect=True,
        )

    tk.Button(
        _icon_row,
        text=tr("gfx.browse_gfx", "Browse GFX >"),
        command=_open_dynmod_gfx_browser,
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 9),
        cursor="hand2",
        padx=8,
        pady=4,
    ).pack(side="right", padx=(4, 0))

    lbl(
        tr(
            "dynamic_modifier.field.enable_trigger",
            "Enable Trigger  (optional - modifier removed when trigger becomes"
            " false)\ne.g.  has_country_flag = TAG_modifier_active",
        )
    )
    v_enable = tk.Text(
        frm,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.MONO_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        height=3,
        wrap="none",
        undo=True,
    )
    v_enable.pack(fill="x", padx=12, pady=2)
    tk.Button(
        frm,
        text=tr("trigger_picker.button", "+ Insert trigger"),
        command=lambda: open_trigger_picker(win, v_enable, on_insert=preview.refresh),
        bg=theme.BG_CARD,
        fg=theme.BLUE,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
        pady=1,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(anchor="e", padx=12, pady=(0, 2))

    sep()
    lbl(
        tr(
            "dynamic_modifier.section.variable_modifiers",
            "VARIABLE MODIFIERS  (modifier_key = variable_name = tooltip_key, one per"
            " line)",
        ),
        bold=True,
    )
    lbl(
        tr(
            "dynamic_modifier.hint.variable_modifiers",
            "Format:  stability_factor = TAG_stability_var = stability_factor_tt\nThe"
            " 3rd value is the tooltip localisation key shown to the player in the"
            " focus reward.\nLeave tooltip blank to omit it:  stability_factor ="
            " TAG_stability_var",
        )
    )
    v_mods = tk.Text(
        frm,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.MONO_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        height=8,
        wrap="none",
        undo=True,
    )
    v_mods.pack(fill="x", padx=12, pady=2)
    v_mods.insert(
        "1.0",
        "stability_factor = TAG_stability_factor_var ="
        " stability_factor_tt\nindustrial_capacity_factory ="
        " TAG_industrial_capacity_factory_var ="
        " industrial_capacity_factory_tt\npolitical_power_factor ="
        " TAG_political_power_var = political_power_gain_tt",
    )
    v_mods.edit_reset()  # an undo must not take the example out
    picker_button(frm, v_mods, "variable").pack(anchor="e", padx=12)

    sep()
    lbl(
        tr(
            "dynamic_modifier.section.constant_modifiers",
            "CONSTANT MODIFIERS  (modifier_key = 0.05, one per line)\nExample: "
            " political_power_gain = 0.1",
        ),
        bold=True,
    )
    lbl(
        tr(
            "dynamic_modifier.hint.constant_modifiers",
            "These are fixed values (not variable-driven).",
        )
    )
    v_const = tk.Text(
        frm,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.MONO_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        height=4,
        wrap="none",
        undo=True,
    )
    v_const.pack(fill="x", padx=12, pady=2)
    picker_button(frm, v_const, "modifier").pack(anchor="e", padx=12)

    sep()
    lbl(
        tr(
            "dynamic_modifier.section.localisation",
            "LOCALISATION  (for the modifier's display name & description)",
        ),
        bold=True,
    )
    lbl(
        tr(
            "dynamic_modifier.field.display_name",
            "Display Name  (shown in national spirits panel)",
        )
    )
    v_loc_name = tk.StringVar(value="My Dynamic Modifier")
    entry(v_loc_name)
    lbl(tr("common.description_no_colon", "Description"))
    v_loc_desc = tk.StringVar(value="Scaling bonuses from economic variables.")
    text_field(frm, v_loc_desc).pack(fill="x", padx=12, pady=2)

    _dm_svars.update(
        {
            "mod_id": v_id,
            "scope": v_scope,
            "icon": v_icon,
            "loc_name": v_loc_name,
            "loc_desc": v_loc_desc,
            "source": v_source,
        }
    )
    _dm_texts.update({"enable": v_enable, "mods": v_mods, "const": v_const})

    # live preview on any change
    for sv in (v_id, v_scope, v_icon, v_loc_name, v_loc_desc):
        sv.trace_add("write", preview.refresh)
    for t in (v_enable, v_mods, v_const):
        on_text_change(t, preview.refresh)
    preview.refresh()

    def _try_restore():
        if not win.winfo_exists():
            return
        saved = choose_restore(
            load_session(_dm_autosave_p, DYN_MOD_SESSION_SCHEMA),
            _session(),
            lambda: messagebox.askyesno(
                tr(
                    "dynamic_modifier.dialog.restore_session.title",
                    "Restore previous session",
                ),
                tr(
                    "dynamic_modifier.dialog.restore_session.body",
                    "A previous Dynamic Modifier session was found.\nRestore it?",
                ),
                parent=win,
            ),
        )
        if saved is None:
            return
        _fill_form(saved)
        preview.refresh()

    win.after(50, _try_restore)
    autosave = Autosave(win, _dm_autosave_p, _session)

    def _save_file():
        if not preview.apply():
            return
        mod_root = app.index.root or filedialog.askdirectory(
            title=tr(
                "filedialog.dynamic_modifier_mod_root",
                "Select your MOD ROOT folder "
                "(the folder that contains common/, localisation/, …)",
            )
        )
        if not mod_root:
            return

        results, errors = save_dyn_mod(
            app.index,
            app.app_config,
            app,
            mod_root,
            on_written=app.note_mod_file_written,
            mid=_modifier_id(),
            name=v_loc_name.get().strip(),
            desc=v_loc_desc.get().strip(),
            source=v_source.get(),
            on_saved=v_source.set,
            is_new_icon=partial(_ask_if_icon_is_new, win),
            **dyn_mod_fields(_state()),
        )

        _show_save_summary(win, mod_root, results, errors)

    def _browse_mod_dynmods():
        if not app.index.loaded or not app.index.root:
            messagebox.showinfo(
                tr("dialog.no_mod_loaded.title", "No Mod Loaded"),
                tr(
                    "dynamic_modifier.dialog.load_mod_to_browse",
                    "Load a mod first to browse existing dynamic modifiers.",
                ),
                parent=win,
            )
            return
        dm_dir = os.path.join(app.index.root, "common", "dynamic_modifiers")
        if not os.path.isdir(dm_dir):
            messagebox.showinfo(
                tr("dialog.not_found.title", "Not Found"),
                tr(
                    "dynamic_modifier.dialog.no_directory",
                    "No common/dynamic_modifiers/ directory found in mod.",
                ),
                parent=win,
            )
            return

        # Scan all files for modifier IDs
        mods = []  # list of (modifier_id, file_path)
        for fp in glob_script_paths(dm_dir):
            try:
                src, encoding = read_file_with_encoding(fp)
                if not src:
                    continue
                parsed = parse_script(src)
                for k, v in parsed.items():
                    if k not in ("_values", "=") and isinstance(v, dict):
                        mods.append((k, fp))
            except OSError, ValueError, RuntimeError:
                pass

        if not mods:
            messagebox.showinfo(
                tr("dynamic_modifier.dialog.no_modifiers.title", "No Modifiers Found"),
                tr(
                    "dynamic_modifier.dialog.no_modifiers.body",
                    "No dynamic modifier definitions found.",
                ),
                parent=win,
            )
            return

        dlg = tk.Toplevel(win)
        dlg.title(tr("dynamic_modifier.browse.title", "Browse Mod Dynamic Modifiers"))
        dlg.configure(bg=theme.BG_DARK)
        setup_dialog(dlg, win, 560, 440)
        dlg.resizable(True, True)
        tk.Label(
            dlg,
            text=tr("dynamic_modifier.browser.header", "BROWSE DYNAMIC MODIFIERS"),
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11, "bold"),
            pady=8,
        ).pack(fill="x", padx=12)
        tk.Label(
            dlg,
            text=tr(
                "dynamic_modifier.browser.description",
                "Select a modifier to load it into the editor.",
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(fill="x", padx=12)
        tk.Frame(dlg, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(4, 0))

        picker = SearchList(
            dlg,
            [(f"{mid:<50}  {os.path.basename(fp)}", (mid, fp)) for mid, fp in mods],
            lambda: _load_selected(),
        )

        def _load_selected():
            selected = picker.selected()
            if not selected:
                return
            modifier_id, fp = selected[0]
            try:
                src, _encoding = read_existing_file(
                    fp,
                    tr(
                        "dynamic_modifier.error.read_modifier",
                        "Could not read modifier '{name}'",
                        name=modifier_id,
                    ),
                )
                script = definition(src, modifier_id)
                if not script:
                    raise ValueError(
                        tr(
                            "dynamic_modifier.error.parse_modifier",
                            "Could not parse modifier '{name}'",
                            name=modifier_id,
                        )
                    )
                values = read_modifier(script)
            except (OSError, ValueError, TypeError, RuntimeError) as exc:
                report_error(
                    str(exc),
                    exc,
                    parent=dlg,
                    title=tr("dialog.parse_error.title", "Parse Error"),
                )
                return

            loc_name, loc_desc = lookup_localisation(
                app.index.root, modifier_id, language=app.app_config.loc_language
            )
            _fill_form({**values, "loc_name": loc_name, "loc_desc": loc_desc})
            known = name_and_desc(modifier_id, loc_name.strip(), loc_desc.strip())
            v_source.set(make_source(fp, src, modifier_id, _form_output(), known))

            preview.stop_editing()
            dlg.destroy()
            app._hint(
                tr(
                    "dynamic_modifier.hint.loaded",
                    "Loaded dynamic modifier '{name}' from {file}",
                    name=modifier_id,
                    file=os.path.basename(fp),
                )
            )

        pack_action_footer(
            dlg, tr("common.load_selected", "Load Selected"), _load_selected
        )

    if app.index.loaded:
        button(
            layout.header,
            tr("common.browse_mod", "Browse Mod"),
            _browse_mod_dynmods,
            theme.BLUE,
        )
    layout.actions(
        save=_save_file,
        save_hint=tr("common.save_to_mod_folder", "Save to Mod Folder"),
        generate=preview.get,
        close=_dynmod_close,
        may_stay=True,
    )
