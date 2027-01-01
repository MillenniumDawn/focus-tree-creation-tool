"""National Spirit / Idea builder wizard."""

import os
import tkinter as tk
from tkinter import filedialog, messagebox

from hoi4cm.core import (
    MODIFIER_CATS,
    MODIFIER_DEFS,
    autosave_path,
    read_existing_file,
    read_file_with_encoding,
    sanitize_component,
    tr,
)
from hoi4cm.data import modifier_entries
from hoi4cm.mod import glob_script_paths, lookup_localisation
from hoi4cm.script.ideas import iter_idea_blocks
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
    build_national_spirit_output,
    file_script,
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
    source_file,
)
from hoi4cm.wizards._pickers import open_trigger_picker
from hoi4cm.wizards._readers import read_edit, read_spirit, record_script
from hoi4cm.wizards._saves import save_spirit
from hoi4cm.wizards._search_list import EntryList, SearchList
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
    show_save_summary,
    svar_get,
    text_get,
)
from hoi4cm.wizards._spirit_names import IdDefaults, spirits_with_these_texts

SPIRIT_SLOTS = (
    "country",
    "hidden_ideas",
    "political_advisor",
    "army_chief",
    "navy_chief",
    "air_chief",
    "high_command",
    "theorist",
    "industrial_concern",
    "materiel_designer",
    "naval_manufacturer",
    "aircraft_manufacturer",
    "tank_manufacturer",
)

SPIRIT_SESSION_SCHEMA = SessionSchema(
    scalar_keys=(
        "mod_id",
        "name_key",
        "picture",
        "slot",
        "cost",
        "removal",
        "loc_name",
        "loc_desc",
        "ai",
    ),
    text_keys=(
        "allowed",
        "available",
        "cancel",
        "visible",
        "on_add",
        "on_remove",
        "rule",
        "extra",
    ),
    with_modifiers=True,
    optional_keys=("source", "ai_key", "id_lines"),
)


def collect_national_spirit_state(svars, text_widgets, modifiers):
    """Collect wizard form state into kwargs for ``build_national_spirit_output``.

    ``svars`` maps scalar field names to ``tk.StringVar``-like objects
    (``.get()``), ``text_widgets`` maps trigger/text names to
    ``tk.Text``-like objects (``.get("1.0", "end")``). Both accept
    duck-typed fakes in tests. ``modifiers`` is the live list of
    ``{key, value}`` dicts.
    """
    return {
        "mod_id": svar_get(svars.get("mod_id") if isinstance(svars, dict) else None),
        "name_key": svar_get(
            svars.get("name_key") if isinstance(svars, dict) else None
        ),
        "picture": svar_get(svars.get("picture") if isinstance(svars, dict) else None),
        "id_lines": svar_get(
            svars.get("id_lines") if isinstance(svars, dict) else None
        ),
        "slot": svar_get(svars.get("slot") if isinstance(svars, dict) else None),
        "cost": svar_get(svars.get("cost") if isinstance(svars, dict) else None),
        "removal_cost": svar_get(
            svars.get("removal") if isinstance(svars, dict) else None
        ),
        "loc_name": svar_get(
            svars.get("loc_name") if isinstance(svars, dict) else None
        ),
        "loc_desc": svar_get(
            svars.get("loc_desc") if isinstance(svars, dict) else None
        ),
        "ai_factor": svar_get(svars.get("ai") if isinstance(svars, dict) else None),
        "ai_key": svar_get(svars.get("ai_key") if isinstance(svars, dict) else None),
        "allowed": text_get(
            text_widgets.get("allowed") if isinstance(text_widgets, dict) else None
        ),
        "available": text_get(
            text_widgets.get("available") if isinstance(text_widgets, dict) else None
        ),
        "cancel": text_get(
            text_widgets.get("cancel") if isinstance(text_widgets, dict) else None
        ),
        "visible": text_get(
            text_widgets.get("visible") if isinstance(text_widgets, dict) else None
        ),
        "on_add": text_get(
            text_widgets.get("on_add") if isinstance(text_widgets, dict) else None
        ),
        "on_remove": text_get(
            text_widgets.get("on_remove") if isinstance(text_widgets, dict) else None
        ),
        "rule": text_get(
            text_widgets.get("rule") if isinstance(text_widgets, dict) else None
        ),
        "extra_modifiers": text_get(
            text_widgets.get("extra") if isinstance(text_widgets, dict) else None
        ),
        "modifiers": list(modifiers) if modifiers is not None else [],
    }


def _spirit_output(app, svars, text_widgets, modifiers):
    """The wizard's output for the form alone, without any loaded script."""
    state = collect_national_spirit_state(svars, text_widgets, modifiers)
    return build_national_spirit_output(
        **state, loc_language=app.app_config.loc_language
    )


def _ideas_target(app, sid, loaded_from):
    """``(mod root, ideas file)`` to save to, or None when the folder prompt closes.

    A spirit loaded from the mod goes back to the file it came from.
    """
    if loaded_from:
        return app.index.root, loaded_from
    if app.edit_ideas_file:
        path = app.edit_ideas_file  # <mod root>/common/ideas/<file>
        return app.index.root or os.path.normpath(f"{path}/../../.."), path
    mod_root = app.index.root or filedialog.askdirectory(
        title=tr(
            "filedialog.spirit_mod_root",
            "Select MOD ROOT folder (common/ideas/ will be used)",
        )
    )
    if not mod_root:
        return None
    file_name = f"{sanitize_component(sid)}.txt"
    return mod_root, os.path.join(mod_root, "common", "ideas", file_name)


def _follow_id(fields, v_id, v_source, allowed):
    """Let the fields that come from the ID, and the tag in ``allowed``, follow it."""
    from_id = IdDefaults("TAG_my_spirit", "TAG")

    def follow(*_args):
        # A session sets the ID first, so its own values replace these.
        shown = {name: field.get() for name, field in fields.items()}
        shown["allowed"] = text_get(allowed)
        changed = from_id.follow(v_id.get(), shown, is_new=not v_source.get())
        for name, value in changed.items():
            if name == "allowed":
                allowed.replace("1.0", "end", value)
            else:
                fields[name].set(value)

    v_id.trace_add("write", follow)


def _may_change_texts(win, mod_root, source, sid, texts):
    """Ask before a save that changes the ``texts`` of other spirits, too."""
    others = spirits_with_these_texts(source, sid, texts, mod_root)
    more = "\n..." if len(others) > 10 else ""
    return not others or messagebox.askyesno(
        tr("spirit.dialog.shared_texts.title", "Shared Texts"),
        tr(
            "spirit.dialog.shared_texts.body",
            "These spirits have the same name and description:\n{names}\n\n"
            "Change the texts for all of them?\n\n"
            "To give this spirit its own, enter another name loc key.",
            names="\n".join(others[:10]) + more,
        ),
        parent=win,
    )


def open_national_spirit_wizard(app):
    """Visual National Spirit / Idea builder with searchable modifier cards."""
    win = tk.Toplevel(app)
    win.title(tr("wizard.national_spirit.title", "National Spirit Builder"))
    layout = WizardLayout(
        win, tr("wizard.national_spirit.header", "NATIONAL SPIRIT BUILDER")
    )
    grab_when_visible(win)

    _sp_autosave = autosave_path("national_spirit.json")

    def _spirit_snapshot():
        values = snapshot_session(_spirit_svars, _spirit_texts)
        return {**values, "modifiers": spirit_modifiers}

    def _on_spirit_close():
        if preview.apply():
            autosave.close()

    # ── State ─────────────────────────────────────────────────────────
    v_source = tk.StringVar()  # the script a loaded or edited spirit came from
    v_ai_key = tk.StringVar()  # what the script calls the value of ai_will_do
    v_id_lines = tk.StringVar()  # the lines it has even when they give its ID
    spirit_modifiers: list[dict[str, str]] = []  # list of {"key": str, "value": str}
    # The fields, filled once the form is built
    _spirit_svars: dict[str, tk.StringVar] = {}
    _spirit_texts: dict[str, tk.Text] = {}

    # ── Output and edits to it ────────────────────────────────────────
    def _spirit_id():
        return v_id.get().strip() or "TAG_my_spirit"

    def _form_output():
        return _spirit_output(app, _spirit_svars, _spirit_texts, spirit_modifiers)

    def _output():
        return apply_source(v_source.get(), _form_output(), _spirit_id())

    def _spirit_script():
        return record_script(v_source.get(), _form_output(), _spirit_id())

    def _fill_form(values):
        """Show the values of a spirit. What isn't in ``values`` stays as it is."""
        if "modifiers" in values:
            values = {"extra": "", **values}
        session = {**_spirit_snapshot(), **values}
        apply_session(session, _spirit_svars, _spirit_texts, spirit_modifiers)
        _refresh_mod_cards()

    def _take_edit(shown, typed):
        script, values = read_edit(read_spirit, shown, typed, _spirit_script())
        _fill_form(values)
        v_source.set(
            edited_source(v_source.get(), script, _form_output(), _spirit_id())
        )

    lfrm = layout.form
    preview = EditablePreview(
        preview_header(layout.preview),
        script_preview(layout.preview),
        output=_output,
        script=_spirit_script,
        take=_take_edit,
    )

    # ── UI helpers ────────────────────────────────────────────────────
    def _sep():
        tk.Frame(lfrm, bg=theme.BORDER_G, height=1).pack(fill="x", padx=8, pady=6)

    def _sec(text):
        tk.Label(
            lfrm,
            text=text,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
            padx=10,
            pady=4,
        ).pack(fill="x")

    def _lbl(text):
        tk.Label(
            lfrm,
            text=text,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
            padx=12,
        ).pack(fill="x")

    def _field(label, var, width=None):
        row = tk.Frame(lfrm, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=10, pady=2)
        tk.Label(
            row,
            text=label,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            width=14,
            anchor="w",
        ).pack(side="left")
        kw = {"width": width} if width else {}
        e = tk.Entry(
            row,
            textvariable=var,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            **kw,
        )
        e.pack(side="left", fill="x", expand=True, ipady=4)
        return e

    def _dropdown(label, var, options):
        row = tk.Frame(lfrm, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=10, pady=2)
        tk.Label(
            row,
            text=label,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            width=14,
            anchor="w",
        ).pack(side="left")
        om = tk.OptionMenu(row, var, *options)
        om.config(
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            activebackground=theme.BORDER_G,
            font=(theme.UI_FONT, 9),
            relief="flat",
            anchor="w",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        om["menu"].config(
            bg=theme.BG_CARD, fg=theme.TEXT, activebackground=theme.BORDER_G
        )
        om.pack(side="left", fill="x", expand=True)

    def _trigger_field(label, height=2, picker=False):
        row = tk.Frame(lfrm, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=10, pady=2)
        label_row = tk.Frame(row, bg=theme.BG_PANEL)
        label_row.pack(fill="x")
        tk.Label(
            label_row,
            text=label,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            anchor="nw",
        ).pack(side="left")
        t = tk.Text(
            row,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            height=height,
            wrap="none",
            undo=True,
        )
        t.pack(fill="x", ipady=2)
        if picker:
            tk.Button(
                label_row,
                text=tr("trigger_picker.button", "+ Insert trigger"),
                command=lambda: open_trigger_picker(win, t, on_insert=preview.refresh),
                bg=theme.BG_CARD,
                fg=theme.BLUE,
                relief="flat",
                font=(theme.UI_FONT, 8),
                cursor="hand2",
                padx=6,
                pady=1,
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
            ).pack(side="right")
        on_text_change(t, preview.refresh)
        return t

    # ── IDENTITY ──────────────────────────────────────────────────────
    _sec(tr("spirit.section.identity", "IDENTITY"))
    v_id = tk.StringVar(value="TAG_my_spirit")
    v_name_key = tk.StringVar(value="TAG_my_spirit")
    v_picture = tk.StringVar(value="GFX_idea_TAG_my_spirit")
    v_slot = tk.StringVar(value="country")
    v_cost = tk.StringVar(value="0")
    v_removal = tk.StringVar(value="-1")
    _field(tr("spirit.field.idea_id", "Idea ID:"), v_id)
    _field(tr("spirit.field.name_loc_key", "Name loc key:"), v_name_key)
    # Picture GFX row with ⊞ browse button
    _gfx_row = tk.Frame(lfrm, bg=theme.BG_PANEL)
    _gfx_row.pack(fill="x", padx=10, pady=2)
    tk.Label(
        _gfx_row,
        text=tr("spirit.field.picture_gfx", "Picture GFX:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        width=14,
        anchor="w",
    ).pack(side="left")
    _gfx_ent = tk.Entry(
        _gfx_row,
        textvariable=v_picture,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    _gfx_ent.pack(side="left", fill="x", expand=True, ipady=4)
    tk.Button(
        _gfx_row,
        text="⊞",
        command=lambda: _open_idea_gfx_browser(),
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 11),
        cursor="hand2",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        padx=4,
    ).pack(side="right", padx=(2, 0))

    # ── Idea GFX picker row  (identical UX to focus GFX picker) ──
    def _open_idea_gfx_browser():
        ideas_root = (
            os.path.join(app.index.root, app.app_config.path_ideas_gfx)
            if app.index.loaded and app.index.root
            else None
        )
        catalog = (
            app.index.graphics_catalog
            if ideas_root and os.path.isdir(ideas_root)
            else None
        )

        if not app.index.loaded or not ideas_root or not os.path.isdir(ideas_root):
            # Fallback: let user pick a folder manually
            folder = filedialog.askdirectory(
                title=tr("filedialog.select_idea_gfx_folder", "Select idea GFX folder")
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
            )
            return

        open_folder_gfx_browser(
            win,
            title=tr("gfx.browser.ideas_title", "GFX Browser  -  Ideas"),
            folders=folders,
            collect_pairs=lambda folder_path, search: collect_image_pairs(
                folder_path, "GFX_idea_", search=search, catalog=catalog
            ),
            on_select=v_picture.set,
            label_prefixes=("GFX_idea_", "GFX_focus_"),
        )

    _dropdown(
        tr("spirit.field.slot", "Slot:"),
        v_slot,
        SPIRIT_SLOTS,
    )
    _field(tr("spirit.field.cost_pp", "Cost (PP):"), v_cost, width=6)
    _field(tr("spirit.field.removal_cost", "Removal cost:"), v_removal, width=6)
    _lbl(
        tr(
            "spirit.hint.removal_cost",
            "  removal_cost = -1  means the spirit cannot be manually removed",
        )
    )

    _sep()
    # ── TRIGGERS ──────────────────────────────────────────────────────
    _sec(tr("spirit.section.triggers", "TRIGGERS  (optional)"))
    t_allowed = _trigger_field(
        tr("spirit.field.allowed", "allowed:"), height=2, picker=True
    )
    t_available = _trigger_field(
        tr("spirit.field.available", "available:"), height=2, picker=True
    )
    t_cancel = _trigger_field(
        tr("spirit.field.cancel", "cancel:"), height=2, picker=True
    )
    t_visible = _trigger_field(
        tr("spirit.field.visible", "visible:"), height=2, picker=True
    )
    t_allowed.insert("1.0", "original_tag = TAG")
    _follow_id(
        {"name_key": v_name_key, "picture": v_picture}, v_id, v_source, t_allowed
    )

    _sep()
    # ── SCRIPTED EFFECTS ──────────────────────────────────────────────
    _sec(tr("spirit.section.scripted_effects", "SCRIPTED EFFECTS  (optional)"))
    t_on_add = _trigger_field(tr("spirit.field.on_add", "on_add:"), height=3)
    t_on_remove = _trigger_field(tr("spirit.field.on_remove", "on_remove:"), height=2)
    _lbl(tr("spirit.example.set_rule", "  e.g.  set_rule = { can_access_market = no }"))

    _sep()
    # ── RULE ──────────────────────────────────────────────────────────
    _sec(tr("spirit.section.rule", "RULE  (optional)"))
    t_rule = _trigger_field(tr("spirit.field.rule", "rule:"), height=2)
    _lbl(tr("spirit.example.rule", "  e.g.  can_access_market = no"))

    _sep()
    # ── MODIFIER BUILDER ──────────────────────────────────────────────
    _sec(tr("spirit.section.modifiers", "MODIFIERS"))
    mod_outer = tk.Frame(lfrm, bg=theme.BG_PANEL)
    mod_outer.pack(fill="x", padx=8, pady=4)

    modifiers = modifier_entries()
    modifier_list = EntryList(
        mod_outer,
        modifiers,
        MODIFIER_CATS,
        lambda: _add_mod_card(),
        focus=False,
        height=8,
    )

    # + Add Modifier button
    tk.Button(
        mod_outer,
        text=tr("modifier.add", "+ Add Modifier"),
        command=lambda: _add_mod_card(),
        bg=theme.GREEN_BG,
        fg=theme.GREEN_LIGHT,
        font=(theme.UI_FONT, 10, "bold"),
        relief="flat",
        pady=6,
        cursor="hand2",
    ).pack(fill="x", padx=2, pady=(4, 2))

    tk.Frame(mod_outer, bg=theme.BORDER_G, height=1).pack(fill="x", pady=4)
    tk.Label(
        mod_outer,
        text=tr("modifier.added", "  ADDED MODIFIERS"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
    ).pack(fill="x")

    mod_box = tk.Frame(mod_outer, bg=theme.BG_PANEL)
    mod_box.pack(fill="x", padx=2)

    def _refresh_mod_cards():
        for w in mod_box.winfo_children():
            w.destroy()
        if not spirit_modifiers:
            tk.Label(
                mod_box,
                text=tr("modifier.none_added", "None -- add modifiers above"),
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 9, "italic"),
            ).pack(anchor="w", padx=6)
            return
        for i, mod in enumerate(spirit_modifiers):
            _draw_mod_card(i, mod)

    def _draw_mod_card(i, mod):
        key = mod["key"]
        defn = MODIFIER_DEFS.get(key, {})
        cat = defn.get("cat", "Custom")
        hint = defn.get("hint", "number")
        desc = defn.get("desc", "")
        known = bool(defn)
        hdr_bg = theme.BG_DARK if known else theme.PURPLE_BG
        bdr = theme.BORDER_G if known else theme.ORANGE

        card = tk.Frame(
            mod_box, bg=theme.BG_CARD, highlightthickness=1, highlightbackground=bdr
        )
        card.pack(fill="x", pady=2)

        hdr = tk.Frame(card, bg=hdr_bg)
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text=f"[{cat}]  {key}",
            bg=hdr_bg,
            fg=theme.TEXT_DIM if known else theme.ORANGE,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
            padx=6,
        ).pack(side="left", fill="x", expand=True)
        tk.Button(
            hdr,
            text="X",
            command=lambda: _rm_mod(i),
            bg=hdr_bg,
            fg=theme.RED,
            relief="flat",
            font=("Georgia", 9),
            cursor="hand2",
            padx=4,
        ).pack(side="right")

        val_row = tk.Frame(card, bg=theme.BG_CARD)
        val_row.pack(fill="x", padx=6, pady=3)
        tk.Label(
            val_row,
            text=tr("common.value_label", "value:"),
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            width=6,
            anchor="w",
        ).pack(side="left")
        vvar = tk.StringVar(value=mod["value"])
        ve = tk.Entry(
            val_row,
            textvariable=vvar,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        ve.pack(side="left", fill="x", expand=True, ipady=3)
        vvar.trace_add("write", lambda *a, idx=i, v=vvar: _update_mod_val(idx, v))

        if hint or desc:
            info = "  {}{}".format(hint, ("  --  " + desc[:70]) if desc else "")
            tk.Label(
                card,
                text=info,
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
                anchor="w",
                padx=6,
            ).pack(fill="x", pady=(0, 3))

    def _add_mod_card():
        for key in modifier_list.selected():
            _name, _widget, value, _hint = modifiers[key]["fields"][0]
            spirit_modifiers.append({"key": key, "value": value})
            _refresh_mod_cards()
            preview.refresh()

    def _rm_mod(idx):
        spirit_modifiers.pop(idx)
        _refresh_mod_cards()
        preview.refresh()

    def _update_mod_val(idx, var):
        if idx < len(spirit_modifiers):
            spirit_modifiers[idx]["value"] = var.get()
            preview.refresh()

    _sep()
    # ── EXTRA / CUSTOM MODIFIERS ──────────────────────────────────────
    _sec(
        tr(
            "spirit.section.extra_modifiers",
            "EXTRA / CUSTOM MODIFIERS  (free text  key = value)",
        )
    )
    t_extra = tk.Text(
        lfrm,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.MONO_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        height=4,
        wrap="none",
    )
    t_extra.pack(fill="x", padx=10, pady=2)
    on_text_change(t_extra, preview.refresh)
    _lbl(
        tr(
            "spirit.example.custom_modifier",
            "  e.g.  modifier_army_sub_unit_Militia_Bat_attack_factor = 0.15",
        )
    )

    _sep()
    # ── LOCALISATION ──────────────────────────────────────────────────
    _sec(tr("spirit.section.localisation", "LOCALISATION"))
    v_loc_name = tk.StringVar(value="My National Spirit")
    v_loc_desc = tk.StringVar(value="A spirit granting special bonuses.")
    _field(tr("common.display_name", "Display name:"), v_loc_name)
    _lbl(tr("common.description", "Description:"))
    text_field(lfrm, v_loc_desc).pack(fill="x", padx=10, pady=2)

    _sep()
    # ── AI ────────────────────────────────────────────────────────────
    _sec(tr("spirit.section.ai", "AI  (optional)"))
    v_ai = tk.StringVar(value="1")
    _field(tr("spirit.field.ai_will_do", "ai_will_do:"), v_ai)

    _spirit_svars.update(
        {
            "mod_id": v_id,
            "name_key": v_name_key,
            "picture": v_picture,
            "id_lines": v_id_lines,
            "slot": v_slot,
            "cost": v_cost,
            "removal": v_removal,
            "loc_name": v_loc_name,
            "loc_desc": v_loc_desc,
            "ai": v_ai,
            "ai_key": v_ai_key,
            "source": v_source,
        }
    )
    _spirit_texts.update(
        {
            "allowed": t_allowed,
            "available": t_available,
            "cancel": t_cancel,
            "visible": t_visible,
            "on_add": t_on_add,
            "on_remove": t_on_remove,
            "rule": t_rule,
            "extra": t_extra,
        }
    )

    # Wire all StringVar fields to live-update the preview
    for var in (
        v_id,
        v_name_key,
        v_picture,
        v_slot,
        v_cost,
        v_removal,
        v_loc_name,
        v_loc_desc,
        v_ai,
    ):
        var.trace_add("write", preview.refresh)

    _refresh_mod_cards()
    preview.refresh()

    def _save_to_mod():
        if not preview.apply():
            return
        sid = _spirit_id()
        loaded_from = source_file("spirit", v_source.get(), sid, app.index.root)
        target = _ideas_target(app, sid, loaded_from)
        name_key = v_name_key.get().strip() or sid
        loc_name, loc_desc = v_loc_name.get().strip(), v_loc_desc.get().strip()
        texts = name_and_desc(name_key, loc_name, loc_desc)
        if target is None or not _may_change_texts(
            win, app.index.root, v_source.get(), sid, texts
        ):
            return
        mod_root, ideas_path = target

        saved, warnings, errs = save_spirit(
            app.index,
            app.app_config,
            app,
            mod_root,
            ideas_path,
            on_written=app.note_mod_file_written,
            sid=sid,
            slot=v_slot.get().strip() or "country",
            rendered=file_script(_form_output()),
            loc_name=loc_name,
            loc_desc=loc_desc,
            name_key=name_key,
            source=v_source.get(),
            on_saved=v_source.set,
        )
        show_save_summary(win, saved, warnings, errs)

    def _browse_existing_spirits():
        if not app.index.loaded or not app.index.root:
            messagebox.showinfo(
                tr("dialog.no_mod_loaded.title", "No Mod Loaded"),
                tr(
                    "spirit.dialog.load_mod_to_browse",
                    "Load a mod first to browse existing spirits.",
                ),
                parent=win,
            )
            return

        ideas_dir = os.path.join(app.index.root, "common", "ideas")
        if not os.path.isdir(ideas_dir):
            messagebox.showinfo(
                tr("dialog.not_found.title", "Not Found"),
                tr(
                    "spirit.dialog.no_ideas_dir",
                    "No common/ideas/ directory found in mod.",
                ),
                parent=win,
            )
            return

        # Scan all .txt files for spirit/idea IDs
        spirits: list[tuple[str, str, str]] = []  # list of (spirit_id, slot, file_path)
        for fp in glob_script_paths(ideas_dir):
            try:
                src, encoding = read_file_with_encoding(fp)
                if not src:
                    continue
                spirits.extend(
                    (sid, slot_key, fp)
                    for slot_key, sid, _block in iter_idea_blocks(parse_script(src))
                )
            except OSError, ValueError, RuntimeError, UnicodeDecodeError:
                pass

        if not spirits:
            messagebox.showinfo(
                tr("spirit.dialog.no_spirits_found.title", "No Spirits Found"),
                tr(
                    "spirit.dialog.no_spirits_found.body",
                    "No spirit/idea definitions found in common/ideas/.",
                ),
                parent=win,
            )
            return

        dlg = tk.Toplevel(win)
        dlg.title(tr("spirit.browse_existing.title", "Browse Existing Spirits"))
        dlg.configure(bg=theme.BG_DARK)
        setup_dialog(dlg, win, 600, 520)
        dlg.resizable(True, True)

        tk.Label(
            dlg,
            text=tr("spirit.browse_existing.header", "BROWSE EXISTING SPIRITS"),
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11, "bold"),
            pady=8,
        ).pack(fill="x", padx=12)
        tk.Label(
            dlg,
            text=tr(
                "spirit.browse_existing.hint",
                "Select a spirit to load it into the editor.",
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(fill="x", padx=12)
        tk.Frame(dlg, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(4, 0))

        picker = SearchList(
            dlg,
            [
                (f"{sid:<42}  [{slot}]  {os.path.basename(fp)}", (sid, slot, fp))
                for sid, slot, fp in spirits
            ],
            lambda: _load_selected(),
            font=(theme.MONO_FONT, 9),
        )

        info_lbl = tk.Label(
            dlg,
            text=tr(
                "spirit.browser.count",
                "{count} spirits found in mod",
                count=len(spirits),
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
        )
        info_lbl.pack(padx=10, anchor="w", pady=(2, 0))

        def _load_selected():
            selected = picker.selected()
            if not selected:
                return
            spirit_id, slot_key, fp = selected[0]
            try:
                src, _encoding = read_existing_file(fp, "ideas file could not be read")
                script = definition(src, spirit_id)
                if not script:
                    raise ValueError(
                        tr(
                            "spirit.error.parse_spirit",
                            "Could not parse spirit '{name}'",
                            name=spirit_id,
                        )
                    )
                values = read_spirit(script)
            except (OSError, ValueError, TypeError, RuntimeError) as exc:
                report_error(
                    str(exc),
                    exc,
                    parent=dlg,
                    title=tr("dialog.parse_error.title", "Parse Error"),
                )
                return

            name_key = values["name_key"]
            loc_name, loc_desc = lookup_localisation(
                app.index.root, name_key, language=app.app_config.loc_language
            )
            texts = {"loc_name": loc_name, "loc_desc": loc_desc}
            _fill_form({**values, **texts, "slot": slot_key})
            known = name_and_desc(name_key, loc_name.strip(), loc_desc.strip())
            v_source.set(make_source(fp, src, spirit_id, _form_output(), known))

            # Set edit target file so Save to Mod updates the correct file
            app.edit_ideas_file = fp

            preview.stop_editing()
            dlg.destroy()
            app._hint(
                tr(
                    "spirit.hint.loaded",
                    "Loaded spirit '{name}' from {file}",
                    name=spirit_id,
                    file=os.path.basename(fp),
                )
            )

        pack_action_footer(
            dlg, tr("common.load_selected", "Load Selected"), _load_selected
        )

    if app.index.loaded:
        button(
            layout.header,
            tr("common.browse_existing", "Browse Existing"),
            _browse_existing_spirits,
            theme.BLUE,
        )
    autosave = Autosave(win, _sp_autosave, _spirit_snapshot)
    layout.actions(
        save=_save_to_mod,
        save_hint=tr("common.save_to_mod_folder", "Save to Mod Folder"),
        generate=preview.get,
        close=_on_spirit_close,
        may_stay=True,
    )

    def _try_restore():
        if not win.winfo_exists():
            return
        saved = choose_restore(
            load_session(_sp_autosave, SPIRIT_SESSION_SCHEMA),
            _spirit_snapshot(),
            lambda: messagebox.askyesno(
                tr("spirit.dialog.restore_session.title", "Restore previous session"),
                tr(
                    "spirit.dialog.restore_session.body",
                    "A previous National Spirit session was found.\nRestore it?",
                ),
                parent=win,
            ),
        )
        if saved is None:
            return
        _fill_form(saved)
        preview.refresh()

    win.after(50, _try_restore)
