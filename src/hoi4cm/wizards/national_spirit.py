# ruff: noqa: E501, F821, UP031, E741, B007, B008, B023, S311
# This file was extracted from hoi4_content_maker.py. The wizard body
# retains the original monolith's style (long lines, ambiguous names,
# percent-format strings, nested helpers referenced before def). Tightening
# any of this is a separate refactor.

"""National Spirit / Idea builder wizard."""

import copy
import os
import re
import threading
import tkinter as tk
import traceback
from collections.abc import Mapping
from tkinter import filedialog, messagebox

from hoi4cm.core import (
    MODIFIER_CATS,
    MODIFIER_DEFS,
    add_error,
    autosave_path,
    get_logger,
    modifiers_in_cat,
    parse_loc_values,
    read_file_with_encoding,
    sanitize_component,
    tr,
)
from hoi4cm.mod import glob_script_paths, lookup_localisation
from hoi4cm.script.ideas import find_idea_block, iter_idea_blocks
from hoi4cm.script.syntax import parse_script, serialize_block
from hoi4cm.ui import (
    ScrollableDropdown,
    open_folder_gfx_browser,
    report_error,
    theme,
)
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.widgets import grab_when_visible
from hoi4cm.wizards._generators import build_national_spirit_output
from hoi4cm.wizards._graphics import browser_folders, collect_image_pairs
from hoi4cm.wizards._saves import save_spirit
from hoi4cm.wizards._session import (
    SessionSchema,
    apply_session,
    choose_restore,
    load_session,
    save_session,
    snapshot_session,
)
from hoi4cm.wizards._shared import (
    format_save_summary,
    make_scrolled_listbox,
    open_trigger_picker,
    pack_action_footer,
    svar_get,
    text_get,
)

SPIRIT_SLOTS = (
    "country",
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
    choices={"slot": SPIRIT_SLOTS},
)


def _spirit_identity(spirit: Mapping[str, object], spirit_id: str) -> tuple[str, str]:
    """Reject blocks and repeated keys before populating either text field."""
    picture = spirit.get("picture", f"GFX_idea_{spirit_id}")
    name_key = spirit.get("name", spirit_id)
    if not isinstance(picture, str) or not isinstance(name_key, str):
        raise ValueError(
            tr(
                "spirit.error.parse_spirit",
                "Could not parse spirit '{name}'",
                name=spirit_id,
            )
        )
    return picture, name_key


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


def spirit_autosave_snapshot(values, modifiers):
    """Return a detached autosave payload from collected scalar values."""
    data = copy.deepcopy(values)
    data["modifiers"] = copy.deepcopy(modifiers)
    return data


def open_national_spirit_wizard(app):
    """Visual National Spirit / Idea builder with searchable modifier cards."""
    win = tk.Toplevel(app)
    win.title(tr("wizard.national_spirit.title", "National Spirit Builder"))
    win.configure(bg=theme.BG_DARK)
    win.geometry("820x860")
    win.resizable(True, True)
    grab_when_visible(win)

    # ── Auto-save on close ─────────────────────────────────────────────
    # Snapshot (detached copy) and the JSON write live in the module-level
    # helpers above; this closure only schedules the worker thread.
    _sp_autosave = autosave_path("national_spirit.json")

    def _spirit_snapshot():
        values = snapshot_session(_spirit_svars, _spirit_texts)
        return spirit_autosave_snapshot(values, spirit_modifiers)

    def _on_spirit_close():
        data = _spirit_snapshot()
        threading.Thread(
            target=save_session, args=(_sp_autosave, data), daemon=True
        ).start()
        win.destroy()

    win.protocol("WM_DELETE_WINDOW", _on_spirit_close)

    # ── State ─────────────────────────────────────────────────────────
    spirit_modifiers = []  # list of {"key": str, "value": str}
    _spirit_svars = {}  # scalar StringVars, filled once the form is built
    _spirit_texts = {}  # editable text boxes, filled once the form is built

    # ── Header ────────────────────────────────────────────────────────
    tk.Label(
        win,
        text=tr("wizard.national_spirit.header", "NATIONAL SPIRIT BUILDER"),
        bg=theme.BG_DARK,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 12, "bold"),
        pady=10,
    ).pack(fill="x", padx=14)
    tk.Frame(win, bg=theme.BORDER_G, height=1).pack(fill="x")

    # ── Two-column layout ─────────────────────────────────────────────
    body = tk.Frame(win, bg=theme.BG_DARK)
    body.pack(fill="both", expand=True)

    # Draggable split — PanedWindow
    paned = tk.PanedWindow(
        body,
        orient="horizontal",
        bg=theme.BORDER_G,
        sashwidth=5,
        sashrelief="flat",
        handlesize=0,
    )
    paned.pack(fill="both", expand=True)

    # LEFT pane (scrollable form)
    left_outer = tk.Frame(paned, bg=theme.BG_PANEL)
    paned.add(left_outer, minsize=300, width=460, stretch="always")

    lc = tk.Canvas(left_outer, bg=theme.BG_PANEL, highlightthickness=0)
    lsb = ThemedScrollbar(left_outer, orient="vertical", command=lc.yview)
    lfrm = tk.Frame(lc, bg=theme.BG_PANEL)
    lc.create_window((0, 0), window=lfrm, anchor="nw")
    lc.configure(yscrollcommand=lsb.set)
    lfrm.bind("<Configure>", lambda e: lc.configure(scrollregion=lc.bbox("all")))
    lc.bind(
        "<Configure>",
        lambda e: (
            lc.itemconfig(lc.find_withtag("all")[0], width=e.width)
            if lc.find_withtag("all")
            else None
        ),
    )
    lfrm.bind(
        "<MouseWheel>", lambda e: lc.yview_scroll(int(-1 * (e.delta / 120)), "units")
    )
    lsb.pack(side="right", fill="y")
    lc.pack(fill="both", expand=True)

    # RIGHT pane (preview)
    right_outer = tk.Frame(paned, bg=theme.BG_DARK)
    paned.add(right_outer, minsize=200, width=360, stretch="always")
    # Preview header with Edit toggle
    prev_hdr = tk.Frame(right_outer, bg=theme.BG_DARK)
    prev_hdr.pack(fill="x", pady=(8, 2))
    tk.Label(
        prev_hdr,
        text=tr("common.output_preview", "  OUTPUT PREVIEW"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        anchor="w",
    ).pack(side="left")
    _edit_mode = [False]  # True while preview text box is editable
    _raw_override: list[str | None] = [None]

    _edit_btn = tk.Button(
        prev_hdr,
        text=tr("common.edit", "Edit"),
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 8, "bold"),
        padx=8,
        pady=1,
        cursor="hand2",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    _edit_btn.pack(side="right", padx=4)

    _save_raw_btn = tk.Button(
        prev_hdr,
        text=tr("common.save_raw", "Save Raw"),
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 8, "bold"),
        padx=8,
        pady=1,
        cursor="hand2",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    _save_raw_btn.pack(side="right", padx=2)

    _lock_lbl = tk.Label(
        prev_hdr,
        text=tr("common.live", "live"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 7, "italic"),
    )
    _lock_lbl.pack(side="right")
    preview_txt = tk.Text(
        right_outer,
        bg=theme.BG_DARK,
        fg=theme.GREEN_PALE,
        font=(theme.MONO_FONT, 9),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        wrap="none",
        state="disabled",
    )
    prev_sb = ThemedScrollbar(right_outer, orient="vertical", command=preview_txt.yview)
    prev_sb.pack(side="right", fill="y", padx=(0, 4))
    preview_txt.configure(yscrollcommand=prev_sb.set)
    preview_txt.pack(fill="both", expand=True, padx=(8, 0), pady=(0, 8))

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
        )
        t.pack(fill="x", ipady=2)
        if picker:
            tk.Button(
                label_row,
                text=tr("trigger_picker.button", "+ Insert trigger"),
                command=lambda tw=t: open_trigger_picker(
                    win, tw, on_insert=_refresh_preview
                ),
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
        t.bind("<KeyRelease>", lambda e: _refresh_preview())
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

    # Search bar — use _sv.set() exclusively (not entry.insert/delete which bypasses textvariable)
    _sv = tk.StringVar()
    _PH = "Search modifiers..."
    search_entry = tk.Entry(
        mod_outer,
        textvariable=_sv,
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    _sv.set(_PH)
    search_entry.pack(fill="x", expand=True, ipady=4, padx=2, pady=(0, 2))

    def _ph_in(e):
        if _sv.get() == _PH:
            _sv.set("")
            search_entry.config(fg=theme.TEXT)

    def _ph_out(e):
        if not _sv.get():
            _sv.set(_PH)
            search_entry.config(fg=theme.TEXT_DIM)

    search_entry.bind("<FocusIn>", _ph_in)
    search_entry.bind("<FocusOut>", _ph_out)

    # Category + dropdown row
    cd_row = tk.Frame(mod_outer, bg=theme.BG_PANEL)
    cd_row.pack(fill="x", pady=2)
    tk.Label(
        cd_row,
        text=tr("common.category", "Category:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left")
    _mc = tk.StringVar(value=MODIFIER_CATS[0])
    cat_om = tk.OptionMenu(
        cd_row, _mc, *MODIFIER_CATS, command=lambda _: _rebuild_mod_dd()
    )
    cat_om.config(
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        activebackground=theme.BORDER_G,
        font=(theme.UI_FONT, 9),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        width=14,
        anchor="w",
    )
    cat_om["menu"].config(
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        activebackground=theme.BORDER_G,
        font=(theme.UI_FONT, 9),
    )
    cat_om.pack(side="left", padx=4)

    dd_frame = tk.Frame(cd_row, bg=theme.BG_PANEL)
    dd_frame.pack(side="left", fill="x", expand=True)
    _mt = tk.StringVar()

    def _rebuild_mod_dd():
        for w in dd_frame.winfo_children():
            w.destroy()
        items = modifiers_in_cat(_mc.get())
        if not items:
            return
        _mt.set(items[0][0])
        dd = ScrollableDropdown(
            dd_frame,
            variable=_mt,
            items=[(k, "{}  ({})".format(k, v["hint"])) for k, v in items],
            width=26,
        )
        dd.pack(fill="x", expand=True)

    _rebuild_mod_dd()

    def _set_cat_menu(cats, on_select_cmd):
        """Repopulate the category OptionMenu with `cats`."""
        menu = cat_om["menu"]
        menu.delete(0, "end")
        for cat in cats:
            menu.add_radiobutton(
                label=cat,
                variable=_mc,
                value=cat,
                command=lambda c=cat: on_select_cmd(c),
            )

    def _filter_mod_dd(*_):
        raw = _sv.get()
        query = "" if raw == _PH else raw.lower().strip()

        if not query:
            # Restore full category list and show category-filtered modifiers
            _set_cat_menu(MODIFIER_CATS, lambda c: [_mc.set(c), _rebuild_mod_dd()])
            if _mc.get() not in MODIFIER_CATS:
                _mc.set(MODIFIER_CATS[0])
            for w in dd_frame.winfo_children():
                w.destroy()
            _rebuild_mod_dd()
            return

        # Filter all modifiers across all categories
        matches = [
            (k, v)
            for k, v in MODIFIER_DEFS.items()
            if query in k.lower()
            or query in v["desc"].lower()
            or query in v["cat"].lower()
        ]

        # Update category dropdown to show only categories that have matches
        matching_cats = sorted(set(v["cat"] for _, v in matches)) if matches else []
        _set_cat_menu(matching_cats or MODIFIER_CATS, lambda c: [_mc.set(c)])
        if matching_cats and _mc.get() not in matching_cats:
            _mc.set(matching_cats[0])

        # Rebuild modifier dropdown with all matches (ignoring category filter while searching)
        for w in dd_frame.winfo_children():
            w.destroy()
        if not matches:
            tk.Label(
                dd_frame,
                text=tr("modifier.none_found", "No modifiers found"),
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 9),
            ).pack(anchor="w")
            return
        _mt.set(matches[0][0])
        dd = ScrollableDropdown(
            dd_frame,
            variable=_mt,
            items=[
                (k, "[{}]  {}  ({})".format(v["cat"], k, v["hint"])) for k, v in matches
            ],
            width=30,
        )
        dd.pack(fill="x", expand=True)

    _sv.trace_add("write", _filter_mod_dd)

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
            command=lambda idx=i: _rm_mod(idx),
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
        key = _mt.get().strip()
        if not key:
            return
        defn = MODIFIER_DEFS.get(key, {})
        hint = defn.get("hint", "number")
        if "bool" in hint:
            default = "yes"
        elif "float" in hint:
            default = "0.05"
        elif "int" in hint:
            default = "1"
        else:
            default = "0.1"
        spirit_modifiers.append({"key": key, "value": default})
        _refresh_mod_cards()
        _refresh_preview()

    def _rm_mod(idx):
        spirit_modifiers.pop(idx)
        _refresh_mod_cards()
        _refresh_preview()

    def _update_mod_val(idx, var):
        if idx < len(spirit_modifiers):
            spirit_modifiers[idx]["value"] = var.get()
            _refresh_preview()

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
    t_extra.bind("<KeyRelease>", lambda e: _refresh_preview())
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
    _field(tr("common.description", "Description:"), v_loc_desc)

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
            "slot": v_slot,
            "cost": v_cost,
            "removal": v_removal,
            "loc_name": v_loc_name,
            "loc_desc": v_loc_desc,
            "ai": v_ai,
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

    # ── Output builder ────────────────────────────────────────────────
    # Headless generator lives in _generators.py (issue #51).
    def _build_output():
        state = collect_national_spirit_state(
            _spirit_svars, _spirit_texts, spirit_modifiers
        )
        return build_national_spirit_output(
            **state, loc_language=app.app_config.loc_language
        )

    def _refresh_preview(*_):
        """Rebuild preview from form fields (no-op in edit mode or raw override)."""
        if _edit_mode[0]:
            return
        if _raw_override[0] is not None:
            return  # raw override takes precedence
        try:
            text = _build_output()
        # intentional: builder may raise any Exception
        except Exception as exc:  # noqa: BLE001
            get_logger("national_spirit").error(
                "Preview build failed: %s", exc, exc_info=True
            )
            add_error(
                f"National spirit preview failed: {exc}\n{traceback.format_exc()}"
            )
            return
        try:
            preview_txt.config(state="normal")
            preview_txt.delete("1.0", "end")
            preview_txt.insert("1.0", text)
            preview_txt.config(state="disabled")
        except tk.TclError:
            pass

    def _get_output_text():
        """Return the text to use for Copy/Save — raw override if set, else live."""
        if _raw_override[0] is not None:
            return _raw_override[0]
        return _build_output()

    def _toggle_edit():
        """Enter/exit raw edit mode.  Does NOT affect the raw override."""
        _edit_mode[0] = not _edit_mode[0]
        if _edit_mode[0]:
            # Entering edit mode — populate box with current output first
            preview_txt.config(state="normal")
            preview_txt.delete("1.0", "end")
            preview_txt.insert("1.0", _get_output_text())
            preview_txt.config(
                bg=theme.GREEN_BG_DIM, highlightbackground=theme.GREEN_LIGHT
            )
            _edit_btn.config(
                text=tr("common.cancel_edit", "Cancel Edit"),
                fg=theme.RED,
                bg=theme.RED_BG,
            )
            _lock_lbl.config(
                text=tr(
                    "common.editing_save_raw_hint",
                    "editing - click Save Raw to keep changes",
                ),
                fg=theme.YELLOW,
            )
        else:
            # Cancel edit — discard changes and go fully back to live-from-fields
            _raw_override[0] = None
            _edit_btn.config(
                text=tr("common.edit", "Edit"), fg=theme.TEXT_DIM, bg=theme.BG_CARD
            )
            _save_raw_btn.config(
                text=tr("common.save_raw", "Save Raw"),
                fg=theme.TEXT_DIM,
                bg=theme.BG_CARD,
            )
            preview_txt.config(bg=theme.BG_DARK, highlightbackground=theme.BORDER_G)
            _lock_lbl.config(text=tr("common.live", "live"), fg=theme.TEXT_DIM)
            _refresh_preview()

    def _save_raw():
        """Save raw preview: parse safe fields back into form, store as override,
        notify user of anything that couldn't be synced to a field."""
        preview_txt.config(state="normal")
        txt = preview_txt.get("1.0", "end").strip()
        _raw_override[0] = txt
        _edit_mode[0] = False
        preview_txt.config(
            state="disabled", bg=theme.BG_DARK, highlightbackground=theme.ORANGE
        )
        _edit_btn.config(
            text=tr("common.edit", "Edit"), fg=theme.TEXT_DIM, bg=theme.BG_CARD
        )

        # ── Parse safe fields from the raw text ──────────────────────────
        changes = []
        warnings = []

        # Section split
        loc_idx = next(
            (i for i, l in enumerate(txt.splitlines()) if "# LOCALISATION" in l), None
        )
        ideas_lines = txt.splitlines()[:loc_idx] if loc_idx else txt.splitlines()
        loc_lines = txt.splitlines()[loc_idx:] if loc_idx else []

        # Localisation scalars
        for key, val in parse_loc_values("\n".join(loc_lines)).items():
            if key.endswith("_desc"):
                if val != v_loc_desc.get():
                    v_loc_desc.set(val)
                    changes.append(
                        tr(
                            "spirit.change.description",
                            "Description → {value}",
                            value=repr(val),
                        )
                    )
            else:
                if val != v_loc_name.get():
                    v_loc_name.set(val)
                    changes.append(
                        tr(
                            "spirit.change.display_name",
                            "Display name → {value}",
                            value=repr(val),
                        )
                    )

        # Walk the ideas block with a state machine
        state = "top"
        depth = 0
        spirit_id = None
        slot_val = None
        current_block = None
        block_buf = []

        def _strip_block(buf):
            """Strip one level of leading tabs from block body lines."""
            out = []
            for l in buf:
                if l.startswith("\t\t\t\t"):
                    out.append(l[4:])
                elif l.startswith("\t\t\t"):
                    out.append(l[3:])
                else:
                    out.append(l)
            return "\n".join(out).strip()

        def _set_text(widget, content, label):
            old = widget.get("1.0", "end").strip()
            if content != old:
                widget.delete("1.0", "end")
                if content:
                    widget.insert("1.0", content)
                changes.append(
                    tr(
                        "spirit.change.block_updated",
                        "{label} block updated",
                        label=label,
                    )
                )

        for ln in ideas_lines:
            s = ln.strip()
            if not s or s.startswith("#"):
                continue

            if state == "top":
                if re.match(r"ideas\s*=\s*\{", s):
                    state = "in_ideas"
                    depth = 1
                continue
            if state == "in_ideas":
                m = re.match(r"(\w+)\s*=\s*\{", s)
                if m:
                    slot_val = m.group(1)
                    state = "in_slot"
                    depth = 2
                continue
            if state == "in_slot":
                m = re.match(r"(\w+)\s*=\s*\{", s)
                if m:
                    spirit_id = m.group(1)
                    state = "in_spirit"
                    depth = 3
                continue
            if state != "in_spirit":
                continue

            if current_block is not None:
                opens = s.count("{")
                closes = s.count("}")
                depth += opens - closes
                if depth <= 3:
                    # block just closed — write to widget
                    content = _strip_block(block_buf)
                    if current_block == "allowed":
                        _set_text(t_allowed, content, "allowed")
                    elif current_block == "available":
                        _set_text(t_available, content, "available")
                    elif current_block == "cancel":
                        _set_text(t_cancel, content, "cancel")
                    elif current_block == "visible":
                        _set_text(t_visible, content, "visible")
                    elif current_block == "on_add":
                        _set_text(t_on_add, content, "on_add")
                    elif current_block == "on_remove":
                        _set_text(t_on_remove, content, "on_remove")
                    elif current_block == "rule":
                        _set_text(t_rule, content, "rule")
                    elif current_block == "modifier":
                        warnings.append(
                            tr(
                                "spirit.warning.modifier_block",
                                "modifier block — modifier cards not updated "
                                "(use Extra / Custom Modifiers field if needed)",
                            )
                        )
                    current_block = None
                    block_buf = []
                    depth = 3
                else:
                    block_buf.append(ln)
                continue

            # Scalar fields
            m = re.match(r"picture\s*=\s*(\S+)", s)
            if m and m.group(1) != v_picture.get():
                v_picture.set(m.group(1))
                changes.append(
                    tr(
                        "spirit.change.picture_gfx",
                        "Picture GFX → {value}",
                        value=repr(m.group(1)),
                    )
                )
                continue
            m = re.match(r"^name\s*=\s*(\S+)", s)
            if m and m.group(1) != v_name_key.get():
                v_name_key.set(m.group(1))
                changes.append(
                    tr(
                        "spirit.change.name_key",
                        "Name key → {value}",
                        value=repr(m.group(1)),
                    )
                )
                continue
            m = re.match(r"cost\s*=\s*(-?\d+(?:\.\d+)?)", s)
            if m and m.group(1) != v_cost.get():
                v_cost.set(m.group(1))
                changes.append(
                    tr("spirit.change.cost", "Cost → {value}", value=m.group(1))
                )
                continue
            m = re.match(r"removal_cost\s*=\s*(-?\d+(?:\.\d+)?)", s)
            if m and m.group(1) != v_removal.get():
                v_removal.set(m.group(1))
                changes.append(
                    tr(
                        "spirit.change.removal_cost",
                        "Removal cost → {value}",
                        value=m.group(1),
                    )
                )
                continue
            m = re.match(r"ai_will_do\s*=\s*\{\s*factor\s*=\s*(\S+)\s*\}", s)
            if m and m.group(1) != v_ai.get():
                v_ai.set(m.group(1))
                changes.append(
                    tr(
                        "spirit.change.ai_will_do",
                        "AI will do → {value}",
                        value=m.group(1),
                    )
                )
                continue

            # Spirit/slot ID changes
            if spirit_id and spirit_id != v_id.get():
                v_id.set(spirit_id)
                changes.append(
                    tr(
                        "spirit.change.idea_id",
                        "Idea ID → {value}",
                        value=repr(spirit_id),
                    )
                )
            if slot_val and slot_val != v_slot.get():
                v_slot.set(slot_val)
                changes.append(
                    tr("spirit.change.slot", "Slot → {value}", value=repr(slot_val))
                )

            # Block openings
            matched_block = False
            for bname in (
                "allowed",
                "available",
                "cancel",
                "visible",
                "on_add",
                "on_remove",
                "rule",
                "modifier",
            ):
                if re.match(rf"{bname}\s*=\s*\{{", s):
                    current_block = bname
                    block_buf = []
                    depth = 4
                    matched_block = True
                    break
            if not matched_block and s not in ("}", "{{"):
                # line inside spirit block we didn't handle
                if not re.match(r"^(picture|name|cost|removal_cost|ai_will_do)\b", s):
                    warnings.append(
                        tr(
                            "spirit.warning.unrecognised_line",
                            "Unrecognised line kept as-is: {line}",
                            line=repr(s),
                        )
                    )

        # Apply spirit_id / slot if not caught inside loop
        if spirit_id and spirit_id != v_id.get():
            v_id.set(spirit_id)
            changes.append(
                tr("spirit.change.idea_id", "Idea ID → {value}", value=repr(spirit_id))
            )
        if slot_val and slot_val != v_slot.get():
            v_slot.set(slot_val)
            changes.append(
                tr("spirit.change.slot", "Slot → {value}", value=repr(slot_val))
            )

        # ── Build notification message ────────────────────────────────────
        _lock_lbl.config(
            text=tr("common.raw_override_active", "raw override active"),
            fg=theme.ORANGE,
        )

        parts = []
        if changes:
            parts.append(
                tr("spirit.review.fields_updated", "Fields updated from your code:")
                + "\n"
                + "\n".join(f"  • {c}" for c in changes)
            )
        if warnings:
            parts.append(
                tr("spirit.review.check_fields", "Please check these manually:")
                + "\n"
                + "\n".join(f"  ⚠ {w}" for w in warnings)
            )
        if not changes and not warnings:
            parts.append(
                tr(
                    "spirit.review.no_changes",
                    "No field changes detected. Raw override saved.",
                )
            )

        parts.append(
            "\n"
            + tr(
                "spirit.review.exports_as_shown",
                "The output will export exactly as shown in the preview.",
            )
        )

        messagebox.showinfo(
            tr("dialog.saved_review.title", "Saved — Review Changes"),
            "\n\n".join(parts),
            parent=win,
        )

    _edit_btn.config(command=_toggle_edit)
    _save_raw_btn.config(command=_save_raw)

    # Wire all StringVar fields to live-update the preview
    for _sv in (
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
        _sv.trace_add("write", _refresh_preview)

    _refresh_mod_cards()
    _refresh_preview()

    def _copy_output():
        txt = _get_output_text()
        win.clipboard_clear()
        win.clipboard_append(txt)
        app._hint(
            tr("spirit.hint.code_copied", "National Spirit code copied to clipboard!")
        )

    def _save_to_mod():
        sid = sanitize_component(
            v_id.get().strip() or "TAG_my_spirit", fallback="TAG_my_spirit"
        )
        full_txt = _get_output_text()

        split_idx = full_txt.find("# LOCALISATION")
        ideas_block = full_txt[:split_idx].strip() if split_idx > 0 else full_txt

        # ── Determine ideas file ──────────────────────────────────────────
        if app.edit_ideas_file:
            ideas_path = app.edit_ideas_file
            mod_root = app.index.root or os.path.dirname(os.path.dirname(ideas_path))
        elif app.index.root:
            mod_root = app.index.root
            ideas_path = os.path.join(mod_root, "common", "ideas", f"{sid}.txt")
        else:
            mod_root = filedialog.askdirectory(
                title=tr(
                    "filedialog.spirit_mod_root",
                    "Select MOD ROOT folder (common/ideas/ will be used)",
                )
            )
            if not mod_root:
                return
            ideas_path = os.path.join(mod_root, "common", "ideas", f"{sid}.txt")

        saved, warnings, errs = save_spirit(
            app.index,
            app.app_config,
            app,
            mod_root,
            ideas_path,
            on_written=app.note_mod_file_written,
            sid=sid,
            slot=v_slot.get().strip() or "country",
            ideas_block=ideas_block,
            loc_name=v_loc_name.get().strip(),
            loc_desc=v_loc_desc.get().strip(),
        )
        msg = format_save_summary(saved, warnings, errs)
        messagebox.showinfo(
            tr("dialog.saved_to_mod.title", "Saved to Mod"), msg, parent=win
        )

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
        spirits = []  # list of (spirit_id, slot, file_path)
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
        dlg.geometry("600x520")
        dlg.resizable(True, True)
        grab_when_visible(dlg)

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

        sv_q = tk.StringVar()
        tk.Entry(
            dlg,
            textvariable=sv_q,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        ).pack(fill="x", padx=10, pady=6, ipady=3)

        frm_list = tk.Frame(dlg, bg=theme.BG_DARK)
        frm_list.pack(fill="both", expand=True, padx=10)
        lb = make_scrolled_listbox(frm_list, font=(theme.MONO_FONT, 9))

        _filtered = list(spirits)

        def _populate(items):
            lb.delete(0, "end")
            for sid, slot_key, fp in items:
                fname = os.path.basename(fp)
                lb.insert("end", f"  {sid:<42}  [{slot_key}]  {fname}")

        def _filter_list(*_):
            q = sv_q.get().lower().strip()
            filtered = [
                (sid, sk, fp)
                for sid, sk, fp in spirits
                if not q
                or q in sid.lower()
                or q in sk.lower()
                or q in os.path.basename(fp).lower()
            ]
            _filtered[:] = filtered
            _populate(filtered)

        sv_q.trace_add("write", _filter_list)
        _populate(spirits)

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

        def _block_to_text(blk, depth=0):
            return serialize_block(blk, indent="\t" * depth, include_bare_values=True)

        def _set_tw(widget, content):
            widget.delete("1.0", "end")
            if content:
                widget.insert("1.0", content)

        def _load_selected():
            sel = lb.curselection()
            if not sel:
                return
            spirit_id, slot_key, fp = _filtered[sel[0]]
            try:
                src, encoding = read_file_with_encoding(fp)
                if src is None or encoding is None:
                    raise OSError("ideas file could not be read")
                spirit = find_idea_block(parse_script(src), slot_key, spirit_id)
                if spirit is None:
                    report_error(
                        tr(
                            "spirit.error.parse_spirit",
                            "Could not parse spirit '{name}'",
                            name=spirit_id,
                        ),
                        parent=dlg,
                        title=tr("dialog.parse_error.title", "Parse Error"),
                    )
                    return
                picture, name_key = _spirit_identity(spirit, spirit_id)
            except (OSError, ValueError, TypeError, RuntimeError) as exc:
                report_error(
                    str(exc),
                    exc,
                    parent=dlg,
                    title=tr("dialog.parse_error.title", "Parse Error"),
                )
                return

            # Populate identity fields
            v_id.set(spirit_id)
            v_slot.set(slot_key)
            v_picture.set(picture)
            v_name_key.set(name_key)
            cost = spirit.get("cost", "")
            v_cost.set(str(cost) if cost else "")
            removal = spirit.get("removal_cost", "")
            v_removal.set(str(removal) if removal else "")
            ai_blk = spirit.get("ai_will_do", {})
            ai_val = str(ai_blk.get("factor", "1")) if isinstance(ai_blk, dict) else "1"
            v_ai.set(ai_val)

            # Populate trigger/effect blocks
            _set_tw(t_allowed, _block_to_text(spirit.get("allowed", {})))
            _set_tw(t_available, _block_to_text(spirit.get("available", {})))
            _set_tw(t_cancel, _block_to_text(spirit.get("cancel", {})))
            _set_tw(t_visible, _block_to_text(spirit.get("visible", {})))
            _set_tw(t_on_add, _block_to_text(spirit.get("on_add", {})))
            _set_tw(t_on_remove, _block_to_text(spirit.get("on_remove", {})))
            _set_tw(t_rule, _block_to_text(spirit.get("rule", {})))
            _set_tw(t_extra, "")

            # Populate modifiers
            spirit_modifiers.clear()
            mod_blk = spirit.get("modifier", {})
            if isinstance(mod_blk, dict):
                for mk, mv in mod_blk.items():
                    if mk == "_values":
                        continue
                    spirit_modifiers.append({"key": mk, "value": str(mv)})
            _refresh_mod_cards()

            loc_name, loc_desc = lookup_localisation(
                app.index.root, spirit_id, language=app.app_config.loc_language
            )
            v_loc_name.set(loc_name)
            v_loc_desc.set(loc_desc)

            # Set edit target file so Save to Mod updates the correct file
            app.edit_ideas_file = fp

            _refresh_preview()
            dlg.destroy()
            app._hint(
                tr(
                    "spirit.hint.loaded",
                    "Loaded spirit '{name}' from {file}",
                    name=spirit_id,
                    file=os.path.basename(fp),
                )
            )

        lb.bind("<Double-Button-1>", lambda e: _load_selected())

        pack_action_footer(
            dlg, tr("common.load_selected", "Load Selected"), _load_selected
        )

    tk.Frame(win, bg=theme.BORDER_G, height=1).pack(fill="x")
    bot = tk.Frame(win, bg=theme.BG_DARK, pady=8)
    bot.pack(fill="x")
    tk.Button(
        bot,
        text=tr("common.copy_to_clipboard", "Copy to Clipboard"),
        command=_copy_output,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=16,
        pady=6,
        cursor="hand2",
    ).pack(side="left", padx=12)
    tk.Button(
        bot,
        text=tr("common.save_to_mod_folder", "Save to Mod Folder"),
        command=_save_to_mod,
        bg=theme.GREEN_BG_DIM,
        fg=theme.GREEN_LIGHT,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=16,
        pady=6,
        cursor="hand2",
    ).pack(side="left", padx=4)
    if app.index.loaded:
        tk.Button(
            bot,
            text=tr("common.browse_existing", "Browse Existing"),
            command=_browse_existing_spirits,
            bg=theme.BG_CARD,
            fg=theme.BLUE,
            relief="flat",
            font=(theme.UI_FONT, 10, "bold"),
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="left", padx=4)
    tk.Button(
        bot,
        text=tr("common.close", "Close"),
        command=_on_spirit_close,
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 10),
        padx=16,
        pady=6,
        cursor="hand2",
    ).pack(side="right", padx=12)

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
        apply_session(saved, _spirit_svars, _spirit_texts, spirit_modifiers)
        _refresh_mod_cards()
        _refresh_preview()

    win.after(50, _try_restore)


# ══════════════════════════════════════════════════════════════════════════════
#  DECISION MAKER WIZARD
#  open_decision_wizard(app)
# ══════════════════════════════════════════════════════════════════════════════
