# ruff: noqa: E501, UP031
"""Settings page: appearance, language, mod detection, GFX paths, logs, etc.

The page covers the canvas area of the main window; the project sidebar stays
visible. It exists only while the editor's active content is "Settings".
"""

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from hoi4cm.core.config import CONFIG_PATH
from hoi4cm.core.i18n import I18N_LANGS, get_language, set_language, tr
from hoi4cm.core.paths import default_hoi4_mod_dir
from hoi4cm.focus_tree.loc import LOC_LANGUAGE_NAMES
from hoi4cm.ui import theme
from hoi4cm.ui.chrome_style import ThemedScrollbar

# Built-in vanilla HOI4 tag names, used as the "Load Vanilla HOI4 Tags" quick-fill.
VANILLA_COUNTRY_TAGS = {
    "GER": "Germany",
    "SOV": "Soviet Union",
    "ENG": "United Kingdom",
    "FRA": "France",
    "USA": "United States",
    "ITA": "Italy",
    "JAP": "Japan",
    "CHI": "China",
    "SPR": "Republican Spain",
    "NAT": "Nationalist Spain",
    "POL": "Poland",
    "HUN": "Hungary",
    "ROM": "Romania",
    "BUL": "Bulgaria",
    "YUG": "Yugoslavia",
    "GRE": "Greece",
    "TUR": "Turkey",
    "IRQ": "Iraq",
    "IRN": "Iran",
    "SAU": "Saudi Arabia",
    "EGY": "Egypt",
    "ETH": "Ethiopia",
    "SOM": "Somalia",
    "ERI": "Eritrea",
    "SYR": "Syria",
    "HEZ": "Hezbollastan",
    "PER": "Persia",
    "CAN": "Canada",
    "AST": "Australia",
    "NZL": "New Zealand",
    "SAF": "South Africa",
    "MEX": "Mexico",
    "BRA": "Brazil",
    "ARG": "Argentina",
    "SWE": "Sweden",
    "NOR": "Norway",
    "DEN": "Denmark",
    "FIN": "Finland",
    "POR": "Portugal",
    "BEL": "Belgium",
    "HOL": "Netherlands",
    "SWI": "Switzerland",
    "CZE": "Czechoslovakia",
    "AUS": "Austria",
    "YEM": "Yemen",
    "AFG": "Afghanistan",
}

# (preset name, path_goals, path_ideas_gfx) — offered as one-click buttons
# under "GFX PATHS".
GFX_PATH_PRESETS = [
    (
        "Vanilla HOI4",
        os.path.join("gfx", "interface", "goals"),
        os.path.join("gfx", "interface", "ideas"),
    ),
    (
        "Millennium Dawn",
        os.path.join("gfx", "interface", "goals"),
        os.path.join("Millennium_Dawn", "gfx", "interface", "ideas"),
    ),
]

# Preview text shown for each loc_token_style setting.
TOKEN_STYLE_PREVIEWS = {
    "colon": "🏳 Soviet Union  ←  [SOV:NameWithFlag] resolved via tag name map",
    "dot": "🏳 SOV  ←  [SOV.GetName] (dot-style)",
    "both": "🏳 Soviet Union  ←  tries [TAG:X] first, then [TAG.X]",
}


def relativize_to_mod_root(path, mod_root):
    """Rewrite an absolute path under mod_root as mod-relative, else leave it alone."""
    if mod_root:
        path_abs = os.path.abspath(path)
        root_abs = os.path.abspath(mod_root)
        try:
            if os.path.commonpath((path_abs, root_abs)) == root_abs:
                return os.path.relpath(path_abs, root_abs)
        except ValueError:
            pass
    return path


SWATCH_ROLES = ("BG_DARK", "BG_PANEL", "TEXT", "BLUE", "GREEN", "ORANGE", "RED")


def settings_host(app):
    """The area the Settings page covers: the canvas and its toolbar."""
    return getattr(getattr(app, "_project_sidebar", None), "canvas_host", app)


def close_settings_page(app):
    """Remove the Settings page, if it is showing."""
    page = getattr(app, "_settings_page", None)
    app._settings_page = None
    if page is not None and page.winfo_exists():
        page.destroy()


def open_settings(app):
    """Show the Settings page over the canvas, built fresh from the config."""
    close_settings_page(app)
    win = tk.Frame(settings_host(app), bg=theme.BG_DARK)
    win.place(relx=0, rely=0, relwidth=1, relheight=1)
    win.lift()
    app._settings_page = win
    sections = []  # (navigation label, section header widget)

    def _close():
        chrome = getattr(app, "_editor_chrome", None)
        if chrome is not None:
            chrome.navigate("Focus Trees")
        else:
            close_settings_page(app)

    save_warning_shown = False

    def _report_save_result(result):
        nonlocal save_warning_shown
        if not result and not save_warning_shown:
            save_warning_shown = True
            messagebox.showwarning(
                tr("settings.save_failed.title", "Settings Not Saved"),
                tr(
                    "settings.save_failed.body",
                    "Could not save settings to {path}. Changes will be lost "
                    "when the app closes.",
                    path=CONFIG_PATH,
                ),
                parent=win,
            )
        return result

    def _save_config():
        return _report_save_result(app.save_user_config())

    header = tk.Frame(win, bg=theme.BG_DARK)
    header.pack(fill="x")
    tk.Label(
        header,
        text=tr("settings.title", "Settings"),
        bg=theme.BG_DARK,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 14, "bold"),
        pady=10,
    ).pack(side="left", padx=16)
    tk.Button(
        header,
        text=tr("settings.back", "Back to editor"),
        command=_close,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        activebackground=theme.BG_HOVER,
        activeforeground=theme.TEXT,
        relief="flat",
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(side="right", padx=12)
    tk.Frame(win, bg=theme.BORDER_G, height=1).pack(fill="x")

    body = tk.Frame(win, bg=theme.BG_PANEL)
    body.pack(fill="both", expand=True)
    nav = tk.Frame(body, bg=theme.BG_DARK, width=190)
    nav.pack(side="left", fill="y")
    nav.pack_propagate(False)
    tk.Frame(body, bg=theme.BORDER_G, width=1).pack(side="left", fill="y")
    content = tk.Frame(body, bg=theme.BG_PANEL)
    content.pack(side="left", fill="both", expand=True)
    sc = tk.Canvas(content, bg=theme.BG_PANEL, highlightthickness=0)
    sb = ThemedScrollbar(content, orient="vertical", command=sc.yview)
    frm = tk.Frame(sc, bg=theme.BG_PANEL)
    sc.create_window((0, 0), window=frm, anchor="nw")
    sc.configure(yscrollcommand=sb.set)
    frm.bind("<Configure>", lambda e: sc.configure(scrollregion=sc.bbox("all")))
    sc.bind(
        "<Configure>",
        lambda e: (
            # A readable column, not the full width of a large window.
            sc.itemconfig(sc.find_withtag("all")[0], width=min(e.width, 760))
            if sc.find_withtag("all")
            else None
        ),
    )
    sb.pack(side="right", fill="y")
    sc.pack(fill="both", expand=True)

    def _sec(text, nav_label=None):
        tk.Frame(frm, bg=theme.BORDER_G, height=1).pack(fill="x", padx=8, pady=(10, 2))
        label = tk.Label(
            frm,
            text=text,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
            padx=10,
            pady=3,
        )
        label.pack(fill="x")
        if nav_label:
            sections.append((nav_label, label))

    def _lbl(text, fg=theme.TEXT_DIM):
        tk.Label(
            frm,
            text=text,
            bg=theme.BG_PANEL,
            fg=fg,
            font=(theme.UI_FONT, 8),
            anchor="w",
            padx=14,
        ).pack(fill="x")

    def _path_row(label, attr):
        row = tk.Frame(frm, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=10, pady=3)
        tk.Label(
            row,
            text=label,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            width=18,
            anchor="w",
        ).pack(side="left")
        var = tk.StringVar(value=getattr(app.app_config, attr, ""))
        e = tk.Entry(
            row,
            textvariable=var,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        e.pack(side="left", fill="x", expand=True, ipady=3)

        def _on_change(*a, _attr=attr, _var=var):
            setattr(app.app_config, _attr, _var.get())
            _save_config()

        var.trace_add("write", _on_change)

        def _browse(v=var):
            root = app.index.root
            start = (
                os.path.join(root, v.get())
                if root and os.path.isdir(os.path.join(root, v.get()))
                else (root if root and os.path.isdir(root) else os.path.expanduser("~"))
            )
            d = filedialog.askdirectory(
                title=tr("filedialog.select_folder", "Select folder"),
                initialdir=start,
            )
            if not d:
                return
            v.set(relativize_to_mod_root(d, app.index.root))

        tk.Button(
            row,
            text=tr("common.browse", "Browse"),
            command=_browse,
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            relief="flat",
            font=(theme.UI_FONT, 8),
            padx=8,
            pady=2,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        ).pack(side="left", padx=(4, 0))

    _sec(
        tr("settings.appearance.section", "APPEARANCE"),
        tr("settings.nav.appearance", "Appearance"),
    )
    theme_var = tk.StringVar(master=win, value=theme.current_theme_id())
    swatches = []  # (frame, preset color)

    def _apply_theme():
        # Recolored in place, so text typed on this page is kept.
        app._set_theme(theme_var.get())
        # The recolor pass maps old role colors to new ones; previews stay fixed.
        for frame, color in swatches:
            frame.configure(bg=color)

    for preset in theme.THEMES.values():
        row = tk.Frame(frm, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=14, pady=2)
        name = preset.name
        if preset.id == theme.DEFAULT_THEME:
            name = f"{name}  {tr('settings.appearance.default', '(default)')}"
        tk.Radiobutton(
            row,
            text=name,
            value=preset.id,
            variable=theme_var,
            command=_apply_theme,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            selectcolor=theme.BG_CARD,
            activebackground=theme.BG_PANEL,
            activeforeground=theme.TEXT,
            highlightcolor=theme.BLUE,
            anchor="w",
            font=(theme.UI_FONT, 10),
        ).pack(side="left")
        swatch_row = tk.Frame(row, bg=theme.BG_PANEL)
        swatch_row.pack(side="right")
        for index, role in enumerate(SWATCH_ROLES):
            # Named so tests can tell previews apart.
            swatch = tk.Frame(
                swatch_row,
                name=f"swatch{index}",
                bg=preset.colors[role],
                width=16,
                height=16,
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
            )
            swatch.pack(side="left", padx=1)
            swatches.append((swatch, preset.colors[role]))
    _lbl(
        tr(
            "settings.appearance.hint",
            "  Applies right away. Open trees, the selection and unsaved edits are kept.",
        )
    )

    _sec(
        tr("settings.language.section", "LANGUAGE"),
        tr("settings.nav.language", "Language"),
    )
    lang_row = tk.Frame(frm, bg=theme.BG_PANEL)
    lang_row.pack(fill="x", padx=10, pady=4)
    tk.Label(
        lang_row,
        text=tr("settings.language.label", "UI language:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        width=18,
        anchor="w",
    ).pack(side="left")
    lang_var = tk.StringVar(value=get_language() or "en")
    lang_combo = ttk.Combobox(
        lang_row,
        textvariable=lang_var,
        state="readonly",
        values=list(I18N_LANGS.keys()),
        width=16,
    )
    lang_combo.pack(side="left")
    lang_name = tk.Label(
        lang_row,
        text=I18N_LANGS.get(lang_var.get(), ""),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        padx=8,
    )
    lang_name.pack(side="left")

    def _apply_lang(*_):
        old = get_language()
        new = lang_var.get()
        saved = _report_save_result(set_language(new))
        lang_name.config(text=I18N_LANGS.get(new, ""))
        if old != new and saved:
            messagebox.showinfo(
                tr("settings.language.changed.title", "Language Changed"),
                tr(
                    "settings.language.changed.body",
                    "Language saved. Restart the app to refresh all existing UI text.",
                ),
                parent=win,
            )

    lang_combo.bind("<<ComboboxSelected>>", _apply_lang)

    loc_lang_row = tk.Frame(frm, bg=theme.BG_PANEL)
    loc_lang_row.pack(fill="x", padx=10, pady=4)
    tk.Label(
        loc_lang_row,
        text=tr("settings.loc_language.label", "HOI4 localisation:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        width=18,
        anchor="w",
    ).pack(side="left")
    loc_lang_var = tk.StringVar(value=app.app_config.loc_language)
    loc_lang_combo = ttk.Combobox(
        loc_lang_row,
        textvariable=loc_lang_var,
        state="readonly",
        values=list(LOC_LANGUAGE_NAMES),
        width=16,
    )
    loc_lang_combo.pack(side="left")
    loc_lang_name = tk.Label(
        loc_lang_row,
        text=LOC_LANGUAGE_NAMES.get(loc_lang_var.get(), ""),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        padx=8,
    )
    loc_lang_name.pack(side="left")

    def _apply_loc_lang(*_):
        app.app_config.loc_language = loc_lang_var.get()
        loc_lang_name.config(
            text=LOC_LANGUAGE_NAMES.get(app.app_config.loc_language, "")
        )
        _save_config()
        if app.index.root and app.index.is_md:
            app.index.rescan_md_money(app.app_config.loc_language)

    loc_lang_combo.bind("<<ComboboxSelected>>", _apply_loc_lang)
    _lbl(
        tr(
            "settings.loc_language.hint",
            "  Controls localisation headers, folders, filenames, and discovery.",
        )
    )

    _sec(
        tr("settings.mod_detection", "MOD DETECTION"),
        tr("settings.nav.mod", "Mod"),
    )
    md_color = theme.PURPLE if app.index.is_md else theme.TEXT_DIM
    _lbl(
        tr(
            "settings.loaded_mod",
            "  Loaded mod:   {mod}",
            mod=(app.index.mod_name or tr("common.none", "None")),
        ),
        fg=md_color,
    )
    _lbl(
        (
            tr(
                "settings.md_detected_yes",
                "  MD detected:  YES  -  MD categories and effects are visible",
            )
            if app.index.is_md
            else tr(
                "settings.md_detected_no",
                "  MD detected:  NO   -  MD categories hidden",
            )
        ),
        fg=md_color,
    )
    _lbl(
        tr(
            "settings.detection_checks",
            "  Detection checks: folder name, descriptor.mod content, "
            "and 00_money_system.txt.",
        )
    )
    _lbl(tr("settings.override_manually", "  You can also override manually:"))

    ovr_row = tk.Frame(frm, bg=theme.BG_PANEL)
    ovr_row.pack(fill="x", padx=10, pady=6)

    def _force(is_md):
        app.app_config.md_mode_override = is_md
        app.index.is_md = is_md
        _save_config()
        app._apply_md_visibility()
        lbl_status.config(
            text=tr(
                "settings.md_overridden",
                "  Overridden:  MD = {state}",
                state=(
                    tr("settings.md_state_on", "ON")
                    if is_md
                    else tr("settings.md_state_off", "OFF")
                ),
            ),
            fg=theme.PURPLE if is_md else theme.GREEN_LIGHT,
        )

    tk.Button(
        ovr_row,
        text=tr("settings.force_md_on", "Force MD ON"),
        command=lambda: _force(True),
        bg=theme.PURPLE_BG,
        fg=theme.PURPLE,
        relief="flat",
        font=(theme.UI_FONT, 9, "bold"),
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(side="left", padx=4)
    tk.Button(
        ovr_row,
        text=tr("settings.force_md_off", "Force MD OFF  (Vanilla)"),
        command=lambda: _force(False),
        bg=theme.GREEN_BG_DIM,
        fg=theme.GREEN_LIGHT,
        relief="flat",
        font=(theme.UI_FONT, 9, "bold"),
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(side="left", padx=4)
    lbl_status = tk.Label(
        frm,
        text="",
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        anchor="w",
        padx=14,
    )
    lbl_status.pack(fill="x")

    # ── MOD PATH ─────────────────────────────────────────────
    _sec(tr("settings.mod_load_path", "MOD LOAD PATH"))
    _lbl(
        tr(
            "settings.mod_load_path.hint1",
            "  Where the Mod button opens by default.",
        )
    )
    _lbl(
        tr(
            "settings.mod_load_path.hint2",
            "  Leave blank to use the HOI4 mod folder automatically.",
        )
    )

    _default_hoi4 = default_hoi4_mod_dir()
    mp_row = tk.Frame(frm, bg=theme.BG_PANEL)
    mp_row.pack(fill="x", padx=10, pady=3)
    tk.Label(
        mp_row,
        text=tr("settings.mod_folder", "Mod folder:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        width=14,
        anchor="w",
    ).pack(side="left")
    mp_var = tk.StringVar(value=app.app_config.custom_mod_path or _default_hoi4)
    mp_ent = tk.Entry(
        mp_row,
        textvariable=mp_var,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.MONO_FONT, 9),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    mp_ent.pack(side="left", fill="x", expand=True, ipady=3)

    def _on_mp_change(*a):
        app.app_config.custom_mod_path = mp_var.get()
        _save_config()

    mp_var.trace_add("write", _on_mp_change)

    def _browse_mod_path():
        d = filedialog.askdirectory(
            title=tr(
                "filedialog.select_default_mod_folder", "Select default mod folder"
            ),
            initialdir=(
                mp_var.get() if os.path.isdir(mp_var.get()) else os.path.expanduser("~")
            ),
        )
        if d:
            mp_var.set(d)

    def _reset_mod_path():
        mp_var.set(_default_hoi4)

    mp_btn_row = tk.Frame(frm, bg=theme.BG_PANEL)
    mp_btn_row.pack(fill="x", padx=10, pady=(0, 4))
    tk.Button(
        mp_btn_row,
        text=tr("common.browse", "Browse"),
        command=_browse_mod_path,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=3,
        cursor="hand2",
    ).pack(side="left", padx=(0, 4))
    tk.Button(
        mp_btn_row,
        text=tr("settings.reset_hoi4_default", "Reset to HOI4 Default"),
        command=_reset_mod_path,
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=3,
        cursor="hand2",
    ).pack(side="left")
    _lbl(
        tr(
            "settings.current_hoi4_default",
            "  Current HOI4 default:  {path}",
            path=_default_hoi4,
        )
    )

    # ── GFX PATHS ─────────────────────────────────────────────────
    _sec(
        tr("settings.gfx_paths", "GFX PATHS  (relative to mod root)"),
        tr("settings.nav.graphics", "Graphics"),
    )
    _lbl(
        tr(
            "settings.focus_icon_gfx_hint",
            "  Focus icon GFX  (gfx/interface/goals/):",
        )
    )
    _path_row(tr("settings.goals_path", "Goals path:"), "path_goals")
    _lbl(
        tr(
            "settings.idea_gfx_hint",
            "  Idea / National Spirit GFX  (gfx/interface/ideas/):",
        )
    )
    _path_row(tr("settings.ideas_gfx_path", "Ideas GFX path:"), "path_ideas_gfx")
    _lbl(tr("settings.reload_hint", "  Changes take effect when you reload the mod."))

    # Preset buttons
    pre_row = tk.Frame(frm, bg=theme.BG_PANEL)
    pre_row.pack(fill="x", padx=10, pady=4)
    tk.Label(
        pre_row,
        text=tr("settings.presets", "Presets:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
    ).pack(side="left", padx=(0, 8))

    for pname, pg, pi in GFX_PATH_PRESETS:

        def _apply(g=pg, i=pi):
            app.app_config.path_goals = g
            app.app_config.path_ideas_gfx = i
            _save_config()
            messagebox.showinfo(
                tr("dialog.preset_applied.title", "Preset Applied"),
                tr(
                    "dialog.preset_applied.body",
                    "Paths updated.\nReload mod to apply.",
                ),
                parent=win,
            )

        tk.Button(
            pre_row,
            text=pname,
            command=_apply,
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            relief="flat",
            font=(theme.UI_FONT, 8),
            padx=8,
            pady=3,
            cursor="hand2",
        ).pack(side="left", padx=2)

    # ── EVENT PICTURE GFX ────────────────────────────────────────
    _sec(
        tr(
            "settings.event_picture_gfx_path",
            "EVENT PICTURE GFX PATH  (relative to mod root)",
        )
    )
    _lbl(
        tr(
            "settings.event_picture_gfx_hint",
            "  Folder containing .dds event pictures (vanilla: gfx/event_pictures/):",
        )
    )
    _path_row(tr("settings.event_pictures", "Event pictures:"), "path_event_pictures")
    _lbl(
        tr(
            "settings.event_gfx_picker_hint",
            "  Changes take effect immediately in the Event Maker GFX picker.",
        )
    )

    # ── EVENT DIMENSION PROFILES ──────────────────────────────────
    _sec(tr("settings.event_picture_profiles", "EVENT PICTURE DIMENSION PROFILES"))
    _lbl(
        tr(
            "settings.event_picture_profiles.hint1",
            "  Define expected pixel dimensions for each profile.",
        )
    )
    _lbl(
        tr(
            "settings.event_picture_profiles.vanilla_hint",
            "  Vanilla: country_event=210x176 px,  news_event=397x165 px",
        )
    )
    _lbl(
        tr(
            "settings.event_picture_profiles.hint2",
            "  Add mod profiles below so the Event Maker can validate your custom GFX.",
        )
    )

    # Active profile selector
    prof_sel_row = tk.Frame(frm, bg=theme.BG_PANEL)
    prof_sel_row.pack(fill="x", padx=10, pady=4)
    tk.Label(
        prof_sel_row,
        text=tr("settings.active_profile", "Active profile:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        width=16,
        anchor="w",
    ).pack(side="left")
    _prof_var = tk.StringVar(value=app.app_config.event_dim_active_profile)
    _prof_cb = ttk.Combobox(
        prof_sel_row,
        textvariable=_prof_var,
        state="readonly",
        width=22,
        font=(theme.UI_FONT, 9),
    )
    _prof_cb.pack(side="left", padx=4)

    def _refresh_prof_list():
        names = sorted(app.app_config.event_dim_profiles.keys())
        _prof_cb["values"] = names
        if _prof_var.get() not in names and names:
            _prof_var.set(names[0])

    def _on_prof_select(evt=None):
        app.app_config.event_dim_active_profile = _prof_var.get()
        _save_config()
        _refresh_prof_list()
        _refresh_profiles_box()

    _prof_cb.bind("<<ComboboxSelected>>", _on_prof_select)
    _refresh_prof_list()

    # Profiles list
    profiles_box = tk.Frame(frm, bg=theme.BG_PANEL)
    profiles_box.pack(fill="x", padx=10, pady=2)

    def _refresh_profiles_box():
        for w in profiles_box.winfo_children():
            w.destroy()
        for pname, dims in sorted(app.app_config.event_dim_profiles.items()):
            cw, ch = dims.get("country", (210, 176))
            nw, nh = dims.get("news", (397, 165))
            is_active = pname == app.app_config.event_dim_active_profile
            row = tk.Frame(
                profiles_box,
                bg=theme.BG_CARD,
                highlightthickness=1,
                highlightbackground=theme.GREEN_LIGHT if is_active else theme.BORDER_G,
            )
            row.pack(fill="x", pady=2)
            badge = (
                tr("settings.event_profile.active", "  ✓ ACTIVE  ") if is_active else ""
            )
            tk.Label(
                row,
                text=badge,
                bg=theme.BG_CARD,
                fg=theme.GREEN_LIGHT if is_active else theme.TEXT_DIM,
                font=(theme.UI_FONT, 8, "bold"),
            ).pack(side="left")
            tk.Label(
                row,
                text=f"{pname}",
                bg=theme.BG_CARD,
                fg=theme.TEXT,
                font=(theme.UI_FONT, 9, "bold"),
                width=18,
                anchor="w",
            ).pack(side="left")
            tk.Label(
                row,
                text=tr(
                    "settings.event_profile.dimensions",
                    "country={country_w}×{country_h}  news={news_w}×{news_h}",
                    country_w=cw,
                    country_h=ch,
                    news_w=nw,
                    news_h=nh,
                ),
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
            ).pack(side="left", padx=8)
            if pname != "vanilla":
                tk.Button(
                    row,
                    text="✕",
                    command=lambda p=pname: _delete_profile(p),
                    bg=theme.BG_CARD,
                    fg=theme.RED,
                    relief="flat",
                    font=(theme.UI_FONT, 9),
                    cursor="hand2",
                    padx=4,
                ).pack(side="right")

    def _delete_profile(pname):
        if pname == "vanilla":
            return
        if not messagebox.askyesno(
            tr("settings.event_profile.delete.title", "Delete"),
            tr(
                "settings.event_profile.delete.body",
                "Delete profile '{name}'?",
                name=pname,
            ),
            parent=win,
        ):
            return
        app.app_config.event_dim_profiles.pop(pname, None)
        if app.app_config.event_dim_active_profile == pname:
            app.app_config.event_dim_active_profile = "vanilla"
            _prof_var.set("vanilla")
        _save_config()
        _refresh_prof_list()
        _refresh_profiles_box()

    _refresh_profiles_box()

    # Add new profile
    _lbl(tr("settings.add_custom_profile", "  Add custom profile:"))
    new_prof_row = tk.Frame(frm, bg=theme.BG_PANEL)
    new_prof_row.pack(fill="x", padx=10, pady=4)

    np_name = tk.StringVar(value="My Mod")
    np_cw = tk.StringVar(value="420")
    np_ch = tk.StringVar(value="176")
    np_nw = tk.StringVar(value="794")
    np_nh = tk.StringVar(value="330")

    def _lbl_s(parent, text, w=None):
        kw = {"bg": theme.BG_PANEL, "fg": theme.TEXT_DIM, "font": (theme.UI_FONT, 8)}
        if w:
            kw["width"] = w
        tk.Label(parent, text=text, **kw).pack(side="left", padx=2)

    def _ent_s(parent, var, width=6):
        tk.Entry(
            parent,
            textvariable=var,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            font=(theme.UI_FONT, 9),
            width=width,
        ).pack(side="left", padx=2)

    _lbl_s(new_prof_row, tr("settings.event_profile.name", "Name:"))
    _ent_s(new_prof_row, np_name, 14)
    _lbl_s(new_prof_row, tr("settings.event_profile.country", "  country:"))
    _ent_s(new_prof_row, np_cw, 5)
    _lbl_s(new_prof_row, "×")
    _ent_s(new_prof_row, np_ch, 5)
    _lbl_s(new_prof_row, tr("settings.event_profile.news", "  news:"))
    _ent_s(new_prof_row, np_nw, 5)
    _lbl_s(new_prof_row, "×")
    _ent_s(new_prof_row, np_nh, 5)

    def _add_profile():
        name = np_name.get().strip()
        if not name:
            messagebox.showerror(
                tr("dialog.error.title", "Error"),
                tr(
                    "settings.event_profile.name_empty",
                    "Profile name cannot be empty.",
                ),
                parent=win,
            )
            return
        try:
            profile = {
                "country": (int(np_cw.get()), int(np_ch.get())),
                "news": (int(np_nw.get()), int(np_nh.get())),
            }
        except ValueError:
            messagebox.showerror(
                tr("dialog.error.title", "Error"),
                tr(
                    "settings.event_profile.dimensions_invalid",
                    "Dimensions must be integers.",
                ),
                parent=win,
            )
            return
        app.app_config.event_dim_profiles[name] = profile
        app.app_config.event_dim_active_profile = name
        _prof_var.set(name)
        _save_config()
        _refresh_prof_list()
        _refresh_profiles_box()

    tk.Button(
        frm,
        text=tr("settings.add_profile", "+ Add Profile"),
        command=_add_profile,
        bg=theme.BG_CARD,
        fg=theme.GREEN_LIGHT,
        relief="flat",
        font=(theme.UI_FONT, 9, "bold"),
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(anchor="w", padx=10, pady=(0, 6))

    # ── EXTRA GFX DIRS ────────────────────────────────────────────
    _sec(tr("settings.extra_gfx_dirs", "EXTRA GFX DIRECTORIES  (absolute paths)"))
    _lbl(
        tr(
            "settings.extra_gfx_dirs.hint1",
            "  Scanned in addition to the paths above.",
        )
    )
    _lbl(
        tr(
            "settings.extra_gfx_dirs.hint2",
            "  Useful for pointing at vanilla HOI4 gfx from within a mod.",
        )
    )

    extra_box = tk.Frame(frm, bg=theme.BG_PANEL)
    extra_box.pack(fill="x", padx=10, pady=4)

    def _refresh_extra():
        for w in extra_box.winfo_children():
            w.destroy()
        if not app.app_config.custom_gfx_dirs:
            tk.Label(
                extra_box,
                text=tr("settings.none_added", "  None added."),
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 9, "italic"),
            ).pack(anchor="w")
            return
        for i, d in enumerate(list(app.app_config.custom_gfx_dirs)):
            row = tk.Frame(
                extra_box,
                bg=theme.BG_CARD,
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
            )
            row.pack(fill="x", pady=1)
            tk.Label(
                row,
                text=d,
                bg=theme.BG_CARD,
                fg=theme.TEXT,
                font=(theme.UI_FONT, 8),
                anchor="w",
                padx=6,
            ).pack(side="left", fill="x", expand=True)
            tk.Button(
                row,
                text="X",
                command=lambda idx=i: [
                    app.app_config.custom_gfx_dirs.pop(idx),
                    _save_config(),
                    _refresh_extra(),
                ],
                bg=theme.BG_CARD,
                fg=theme.RED,
                relief="flat",
                font=("Georgia", 9),
                cursor="hand2",
                padx=4,
            ).pack(side="right")

    _refresh_extra()

    def _add_dir():
        d = filedialog.askdirectory(
            title=tr("filedialog.select_extra_gfx_folder", "Select extra GFX folder")
        )
        if d and d not in app.app_config.custom_gfx_dirs:
            app.app_config.custom_gfx_dirs.append(d)
            _save_config()
            _refresh_extra()

    tk.Button(
        frm,
        text=tr("settings.add_extra_gfx_folder", "+ Add Extra GFX Folder"),
        command=_add_dir,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9, "bold"),
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(anchor="w", padx=10, pady=4)

    # ── LOGS ──────────────────────────────────────────────────────
    _sec(
        tr("settings.session_log", "SESSION LOG"),
        tr("settings.nav.log", "Session log"),
    )
    _lbl(
        tr(
            "settings.session_log.hint",
            "  All errors and warnings captured during this session.",
        )
    )

    log_box_frame = tk.Frame(
        frm, bg=theme.BG_DARK, highlightthickness=1, highlightbackground=theme.BORDER_G
    )
    log_box_frame.pack(fill="x", padx=10, pady=4)

    log_sb = ThemedScrollbar(log_box_frame, orient="vertical")
    log_txt = tk.Text(
        log_box_frame,
        bg=theme.BG_DARK,
        fg=theme.TEXT_SOFT,
        font=(theme.MONO_FONT, 8),
        relief="flat",
        wrap="none",
        height=10,
        state="disabled",
        yscrollcommand=log_sb.set,
        selectbackground=theme.FC_SEL,
    )
    log_sb.config(command=log_txt.yview)
    log_sb.pack(side="right", fill="y")
    log_txt.pack(fill="x", expand=True)

    log_txt.tag_configure("ts", foreground=theme.BORDER_G)
    log_txt.tag_configure("err", foreground=theme.RED_LIGHT)
    log_txt.tag_configure("ok", foreground=theme.GREEN_LIGHT)
    log_txt.tag_configure("sep", foreground=theme.BORDER)
    log_txt.tag_configure("tb", foreground=theme.TEXT_SOFT)

    def _refresh_log():
        log_txt.config(state="normal")
        log_txt.delete("1.0", "end")
        entries = app._error_entries
        if not entries:
            log_txt.insert(
                "end",
                tr(
                    "settings.no_errors_recorded",
                    "  No errors recorded - running clean.\n",
                ),
                "ok",
            )
        else:
            for ts, msg in entries:
                log_txt.insert("end", "[%s]  " % ts, "ts")
                lines = msg.splitlines()
                log_txt.insert("end", lines[0] + "\n", "err")
                for line in lines[1:]:
                    log_txt.insert("end", line + "\n", "tb")
                log_txt.insert("end", "─" * 72 + "\n", "sep")
        log_txt.config(state="disabled")
        log_txt.see("end")

    _refresh_log()

    log_btn_row = tk.Frame(frm, bg=theme.BG_PANEL)
    log_btn_row.pack(fill="x", padx=10, pady=(0, 6))

    tk.Button(
        log_btn_row,
        text=tr("common.refresh", "Refresh"),
        command=_refresh_log,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=3,
        cursor="hand2",
    ).pack(side="left", padx=(0, 4))
    tk.Button(
        log_btn_row,
        text=tr("settings.open_full_log", "Open Full Log Window"),
        command=app._show_error_log,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=3,
        cursor="hand2",
    ).pack(side="left", padx=(0, 4))

    def _clear_log():
        app._error_entries.clear()
        if hasattr(app, "_errlog_btn"):
            app._errlog_btn.config(
                text=tr("menu.error_log", "Log"), fg=theme.TEXT_DIM, bg=theme.BG_PANEL
            )
        _refresh_log()

    tk.Button(
        log_btn_row,
        text=tr("common.clear", "Clear"),
        command=_clear_log,
        bg=theme.RED_BG,
        fg=theme.RED_LIGHT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=3,
        cursor="hand2",
    ).pack(side="left")

    # ── COUNTRY TAG NAMES ─────────────────────────────────────────
    _sec(
        tr(
            "settings.country_tag_names",
            "COUNTRY TAG NAMES  (for Decision Maker preview)",
        ),
        tr("settings.nav.decision_preview", "Decision preview"),
    )
    _lbl(
        tr(
            "settings.country_tag_names.hint1",
            "  Map TAG codes to display names shown in the preview.",
        )
    )
    _lbl(
        tr(
            "settings.country_tag_names.hint2",
            "  e.g.  SOV -> Soviet Union,  ERI -> Eritrea,  GER -> Germany",
        )
    )

    tag_table = tk.Frame(frm, bg=theme.BG_PANEL)
    tag_table.pack(fill="x", padx=10, pady=4)

    def _refresh_tag_table():
        for w in tag_table.winfo_children():
            w.destroy()
        tags = dict(app.app_config.country_tag_names)
        if not tags:
            tk.Label(
                tag_table,
                text=tr(
                    "settings.no_tag_mappings",
                    "  No tag mappings defined. Add below or load vanilla defaults.",
                ),
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8, "italic"),
            ).pack(anchor="w")
        else:
            hdr = tk.Frame(tag_table, bg=theme.BG_DARK)
            hdr.pack(fill="x", pady=(0, 2))
            for txt, w in [
                ("TAG", 6),
                ("->", 3),
                (tr("settings.display_name", "Display Name"), 22),
                ("", 4),
            ]:
                tk.Label(
                    hdr,
                    text=txt,
                    bg=theme.BG_DARK,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8, "bold"),
                    width=w,
                    anchor="w",
                ).pack(side="left", padx=2)
            for tag in sorted(tags.keys()):
                name = tags[tag]
                row = tk.Frame(
                    tag_table,
                    bg=theme.BG_CARD,
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                )
                row.pack(fill="x", pady=1)
                # Editable tag
                tv = tk.StringVar(value=tag)
                nv = tk.StringVar(value=name)
                te = tk.Entry(
                    row,
                    textvariable=tv,
                    bg=theme.BG_CARD,
                    fg=theme.GOLD,
                    insertbackground=theme.GOLD,
                    font=(theme.MONO_FONT, 9, "bold"),
                    relief="flat",
                    width=6,
                    highlightthickness=0,
                )
                te.pack(side="left", padx=(4, 2), ipady=2)
                tk.Label(
                    row,
                    text="→",
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 9),
                ).pack(side="left")
                ne = tk.Entry(
                    row,
                    textvariable=nv,
                    bg=theme.BG_CARD,
                    fg=theme.TEXT,
                    insertbackground=theme.TEXT,
                    font=(theme.UI_FONT, 9),
                    relief="flat",
                    width=24,
                    highlightthickness=0,
                )
                ne.pack(side="left", padx=(2, 4), fill="x", expand=True, ipady=2)

                def _save_row(old_tag=tag, tv=tv, nv=nv):
                    new_tag = tv.get().strip().upper()
                    new_name = nv.get().strip()
                    if not new_tag:
                        return
                    # Remove old key, add updated
                    app.app_config.country_tag_names.pop(old_tag, None)
                    if new_name:
                        app.app_config.country_tag_names[new_tag] = new_name
                    _save_config()

                te.bind("<FocusOut>", lambda e, f=_save_row: f())
                ne.bind("<FocusOut>", lambda e, f=_save_row: f())
                te.bind("<Return>", lambda e, f=_save_row: f())
                ne.bind("<Return>", lambda e, f=_save_row: f())
                tk.Button(
                    row,
                    text="✕",
                    command=lambda t=tag: [
                        app.app_config.country_tag_names.pop(t, None),
                        _save_config(),
                        _refresh_tag_table(),
                    ],
                    bg=theme.BG_CARD,
                    fg=theme.RED,
                    relief="flat",
                    font=(theme.UI_FONT, 9),
                    cursor="hand2",
                    padx=4,
                ).pack(side="right")

    _refresh_tag_table()

    # Add new tag row
    add_tag_row = tk.Frame(frm, bg=theme.BG_PANEL)
    add_tag_row.pack(fill="x", padx=10, pady=4)
    new_tag_v = tk.StringVar()
    new_name_v = tk.StringVar()
    tk.Label(
        add_tag_row,
        text=tr("settings.tag", "TAG:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left")
    tk.Entry(
        add_tag_row,
        textvariable=new_tag_v,
        bg=theme.BG_CARD,
        fg=theme.GOLD,
        insertbackground=theme.GOLD,
        font=(theme.MONO_FONT, 9, "bold"),
        relief="flat",
        width=7,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(side="left", padx=(2, 8), ipady=3)
    tk.Label(
        add_tag_row,
        text=tr("settings.name", "Name:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left")
    tk.Entry(
        add_tag_row,
        textvariable=new_name_v,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.TEXT,
        font=(theme.UI_FONT, 9),
        relief="flat",
        width=22,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(side="left", padx=(2, 8), ipady=3)

    def _add_tag_entry():
        t = new_tag_v.get().strip().upper()
        n = new_name_v.get().strip()
        if not t or not n:
            messagebox.showwarning(
                tr("dialog.missing_data.title", "Missing data"),
                tr("dialog.tag_name_required", "Both TAG and Name are required."),
                parent=win,
            )
            return
        app.app_config.country_tag_names[t] = n
        _save_config()
        new_tag_v.set("")
        new_name_v.set("")
        _refresh_tag_table()

    tk.Button(
        add_tag_row,
        text=tr("common.add", "+ Add"),
        command=_add_tag_entry,
        bg=theme.BG_CARD,
        fg=theme.GREEN,
        relief="flat",
        font=(theme.UI_FONT, 9, "bold"),
        padx=10,
        pady=3,
        cursor="hand2",
    ).pack(side="left", padx=(0, 6))

    # Quick-fill vanilla button
    def _fill_vanilla():
        count = 0
        for t, n in VANILLA_COUNTRY_TAGS.items():
            if t not in app.app_config.country_tag_names:
                app.app_config.country_tag_names[t] = n
                count += 1
        _save_config()
        _refresh_tag_table()
        messagebox.showinfo(
            tr("dialog.vanilla_tags.title", "Vanilla Tags"),
            tr(
                "dialog.vanilla_tags.body",
                "Added {count} vanilla TAG mappings.",
                count=count,
            ),
            parent=win,
        )

    tk.Button(
        frm,
        text=tr("settings.load_vanilla_tags", "Load Vanilla HOI4 Tags"),
        command=_fill_vanilla,
        bg=theme.GREEN_BG_DIM,
        fg=theme.GREEN_LIGHT,
        relief="flat",
        font=(theme.UI_FONT, 9, "bold"),
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(anchor="w", padx=10, pady=(0, 4))
    tk.Button(
        frm,
        text=tr("settings.clear_all_tags", "Clear All Tags"),
        command=lambda: [
            app.app_config.country_tag_names.clear(),
            _save_config(),
            _refresh_tag_table(),
        ],
        bg=theme.RED_BG,
        fg=theme.RED,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(anchor="w", padx=10, pady=(0, 8))

    # ── LOC TOKEN STYLE ────────────────────────────────────────────
    _sec(
        tr(
            "settings.loc_token_style",
            "LOCALISATION TOKEN STYLE  (Decision Maker preview)",
        )
    )
    _lbl(
        tr(
            "settings.loc_token_style.hint1",
            "  Tells the preview how to parse scripted loc tokens in decision names.",
        )
    )
    _lbl(
        tr(
            "settings.loc_token_style.hint2",
            "  Colon-style  [SOV:NameWithFlag]  - used by most vanilla decisions.",
        )
    )
    _lbl(
        tr(
            "settings.loc_token_style.hint3",
            "  Dot-style    [SOV.GetName]        - used by some mods.",
        )
    )

    tok_row = tk.Frame(frm, bg=theme.BG_PANEL)
    tok_row.pack(fill="x", padx=10, pady=6)
    _tok_var = tk.StringVar(value=app.app_config.loc_token_style)

    def _on_tok_change(*_):
        app.app_config.loc_token_style = _tok_var.get()
        _save_config()

    for val, label, hint in [
        (
            "colon",
            tr("settings.loc_token_style.colon", "Colon-style   [TAG:NameWithFlag]"),
            tr(
                "settings.loc_token_style.colon_hint",
                "Standard HOI4 vanilla format",
            ),
        ),
        (
            "dot",
            tr("settings.loc_token_style.dot", "Dot-style     [TAG.GetName]"),
            tr(
                "settings.loc_token_style.dot_hint",
                "Some modded/scripted loc format",
            ),
        ),
        (
            "both",
            tr("settings.loc_token_style.both", "Both styles"),
            tr(
                "settings.loc_token_style.both_hint",
                "Try colon first, fall back to dot",
            ),
        ),
    ]:
        rb_row = tk.Frame(tok_row, bg=theme.BG_PANEL)
        rb_row.pack(anchor="w", pady=1)
        tk.Radiobutton(
            rb_row,
            variable=_tok_var,
            value=val,
            text=label,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            selectcolor=theme.BG_CARD,
            activebackground=theme.BG_PANEL,
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            command=_on_tok_change,
        ).pack(side="left")
        tk.Label(
            rb_row,
            text=f"  — {hint}",
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
        ).pack(side="left")

    # Live preview
    tok_prev = tk.Frame(
        frm, bg=theme.BG_CARD, highlightthickness=1, highlightbackground=theme.BORDER_G
    )
    tok_prev.pack(fill="x", padx=10, pady=(0, 8))
    tk.Label(
        tok_prev,
        text=tr("settings.preview_token_parsing", "  Preview token parsing:"),
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
    ).pack(anchor="w", padx=6, pady=(4, 0))
    tok_prev_lbl = tk.Label(
        tok_prev,
        text="",
        bg=theme.BG_CARD,
        fg=theme.BLUE_PALE,
        font=(theme.UI_FONT, 9),
        anchor="w",
        padx=12,
        pady=4,
    )
    tok_prev_lbl.pack(fill="x")

    def _update_tok_preview(*_):
        tok_prev_lbl.config(text="  " + TOKEN_STYLE_PREVIEWS.get(_tok_var.get(), ""))

    _tok_var.trace_add("write", _update_tok_preview)
    _update_tok_preview()

    # ── BOTTOM BAR ────────────────────────────────────────────────
    tk.Frame(frm, bg=theme.BORDER_G, height=1).pack(fill="x", padx=8, pady=(12, 2))
    tk.Label(
        frm,
        text=tr("settings.saved_to", "  Settings saved to:  {path}", path=CONFIG_PATH),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 7, "italic"),
        anchor="w",
        padx=10,
        pady=4,
    ).pack(fill="x")
    tk.Frame(win, bg=theme.BORDER_G, height=1).pack(fill="x")
    bot_bar = tk.Frame(win, bg=theme.BG_DARK)
    bot_bar.pack(fill="x")
    tk.Button(
        bot_bar,
        text=tr("settings.save_and_close", "Save & Close"),
        command=lambda: [_save_config(), _close()],
        bg=theme.GREEN_BG,
        fg=theme.GREEN_LIGHT,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=16,
        pady=6,
        cursor="hand2",
    ).pack(side="right", padx=12, pady=6)
    tk.Button(
        bot_bar,
        text=tr("common.close", "Close"),
        command=_close,
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 10),
        padx=16,
        pady=6,
        cursor="hand2",
    ).pack(side="right", padx=4, pady=6)

    # ── SECTION LIST AND SCROLLING ────────────────────────────────
    def _jump(widget):
        sc.update_idletasks()
        sc.yview_moveto(widget.winfo_y() / max(frm.winfo_height(), 1))

    tk.Frame(nav, bg=theme.BG_DARK, height=8).pack(fill="x")
    for nav_label, section in sections:
        tk.Button(
            nav,
            text=nav_label,
            command=lambda w=section: _jump(w),
            anchor="w",
            bg=theme.BG_DARK,
            fg=theme.TEXT_MUTED,
            activebackground=theme.BG_HOVER,
            activeforeground=theme.TEXT,
            highlightcolor=theme.BLUE,
            relief="flat",
            bd=0,
            padx=18,
            pady=6,
            cursor="hand2",
            font=(theme.UI_FONT, 10),
        ).pack(fill="x")

    def _wheel(event):
        sc.yview_scroll(-3 if (event.num == 4 or event.delta > 0) else 3, "units")
        return "break"

    scrolling = [sc, frm]
    while scrolling:
        widget = scrolling.pop()
        scrolling.extend(widget.winfo_children())
        # Lists and text boxes keep their own wheel scrolling.
        if not isinstance(widget, (tk.Text, tk.Listbox, ttk.Combobox)):
            for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                widget.bind(sequence, _wheel, add="+")
    return win
