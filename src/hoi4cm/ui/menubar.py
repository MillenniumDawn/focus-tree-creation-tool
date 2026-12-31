"""The header row: sidebar toggle, menus, theme picker, settings and log."""

import tkinter as tk
from collections.abc import Callable
from functools import partial
from tkinter import ttk

from hoi4cm.core.desktop import open_external
from hoi4cm.core.i18n import tr
from hoi4cm.ui import theme
from hoi4cm.ui.dropdown import MenuController, MenuItem, MenuItems
from hoi4cm.ui.error_report import report_error
from hoi4cm.ui.project_sidebar import sidebar_icon
from hoi4cm.ui.retranslate import remember
from hoi4cm.ui.shortcuts import hint, open_shortcuts_dialog
from hoi4cm.ui.widgets import Tooltip

DOCS_URL = "https://millenniumdawn.github.io/focus-tree-creation-tool/"


def open_documentation() -> None:
    """Open the user guide in the default web browser, or show its address."""
    try:
        open_external(DOCS_URL)
    except OSError as exc:
        report_error(
            tr(
                "menu.documentation.failed",
                "Could not open your web browser. The user guide is at:\n{url}",
                url=DOCS_URL,
            ),
            exc,
        )


def build_theme_picker(app, parent) -> ttk.Combobox:
    """A header dropdown that switches the color theme, like Settings > Appearance."""
    ids = list(theme.THEMES)
    names = [theme.THEMES[theme_id].name for theme_id in ids]
    picker = ttk.Combobox(
        parent,
        values=names,
        state="readonly",
        width=max(len(name) for name in names) + 1,
        takefocus=True,
        font=(theme.UI_FONT, 9),
    )

    def sync():
        current = theme.current_theme_id()
        if current in ids:
            picker.current(ids.index(current))

    def chosen(_event=None):
        app._set_theme(ids[picker.current()])
        picker.selection_clear()
        app.focus_set()

    picker.bind("<<ComboboxSelected>>", chosen)
    app._sync_theme_picker = sync
    sync()
    Tooltip(picker, tr("menu.theme.tip", "Color theme"))
    return picker


def build_menubar(app, toolbar, tutorial_command=None) -> MenuController:
    """Build the menu bar and return its dropdown controller."""
    # ── MENU BAR ──────────────────────────────────────────────
    menubar = tk.Frame(toolbar, bg=theme.BG_DEEP, height=30)
    menubar.pack(fill="x")
    menubar.pack_propagate(False)
    tk.Frame(menubar, bg=theme.BORDER_G, height=1).place(relx=0, rely=1, relwidth=1)

    # One toggle for the sidebar, at the window's edge like the sidebar itself.
    scale = app.winfo_fpixels("1i") / 96
    app._sidebar_icons = (
        sidebar_icon(app, "sidebar_collapse", 18, scale),
        sidebar_icon(app, "sidebar_expand", 18, scale),
    )
    app._sidebar_toggle_btn = tk.Button(
        menubar,
        image=app._sidebar_icons[0],
        command=app._toggle_focus_list,
        bg=theme.BG_DEEP,
        activebackground=theme.BG_HOVER,
        relief="flat",
        bd=0,
        padx=8,
        cursor="hand2",
        takefocus=True,
    )
    app._sidebar_toggle_btn.pack(side="left", padx=(4, 0))
    Tooltip(
        app._sidebar_toggle_btn,
        tr("toolbar.sidebar.tip", "Collapse or restore sidebar (F)"),
    )
    tk.Label(
        menubar,
        text=tr("app.brand", "HOI4 CONTENT MAKER"),
        bg=theme.BG_DEEP,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        padx=12,
    ).pack(side="left")
    tk.Frame(menubar, bg=theme.BORDER_G, width=1, height=18).pack(side="left", padx=2)

    # ── Menus ─────────────────────────────────────────────────
    controller = MenuController(app)

    def _menu_btn(menu_key: str, label: str, items: Callable[[], MenuItems]) -> None:
        btn = tk.Button(
            menubar,
            text=label,
            bg=theme.BG_DEEP,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9, "bold"),
            relief="flat",
            padx=10,
            pady=0,
            cursor="hand2",
            bd=0,
            highlightthickness=0,
            activebackground=theme.BG_HOVER,
            activeforeground=theme.TEXT,
        )
        btn.pack(side="left")
        # "Edit" is also common.edit, which French translates differently.
        remember(btn, f"menu.{menu_key}")
        controller.add_menu(menu_key, btn, items)

    # ── FILE MENU ─────────────────────────────────────────────
    # File holds every app command except Import, Edit and Help, so the header
    # row stays short. Submenus keep the list itself short.
    _menu_btn(
        "file",
        tr("menu.file", "File"),
        lambda: [
            MenuItem(
                tr("menu.new_tree", "New Tree"),
                app._new_tree_dialog,
                hint("new_tree"),
                tr(
                    "menu.new_tree.tip",
                    "Start fresh - set country tag and auto-prefix all focus IDs.",
                ),
            ),
            MenuItem(
                tr("menu.save_project", "Save Project"),
                app._save,
                hint("save"),
                tr(
                    "menu.save_project.tip",
                    "Save the current project to its .json file, or choose a location"
                    " for the first save.",
                ),
                "save_project",
            ),
            MenuItem(
                tr("menu.save_project_as", "Save Project As"),
                app._save_as,
                hint("save_as"),
                tr(
                    "menu.save_project_as.tip",
                    "Save a copy under a new .json filename.",
                ),
                "save_project_as",
            ),
            MenuItem(
                tr("menu.load_project", "Load Project"),
                app._load,
                hint("load"),
                tr(
                    "menu.load_project.tip",
                    "Open a previously saved .json project file.",
                ),
            ),
            None,
            MenuItem(
                tr("menu.load_mod", "Load Mod"),
                app._load_mod,
                "",
                tr(
                    "menu.load_mod.tip",
                    "Point to your mod root folder to browse GFX and enable direct"
                    " export.",
                ),
                "load_mod",
            ),
            MenuItem(
                tr("menu.recent_mods", "Recent Mods"),
                item_key="recent_mods",
                submenu=tuple(
                    MenuItem(path, partial(app._load_mod_path, path))
                    for path in app.app_config.recent_mods
                )
                or (MenuItem(tr("menu.no_recent_files", "(no recent files)")),),
            ),
            MenuItem(
                tr("menu.set_edit_targets", "Set Edit Targets"),
                app._show_post_load_prompt,
                "",
                tr(
                    "menu.set_edit_targets.tip",
                    "Choose the files for new ideas, events and texts, and the one "
                    "that an export writes the focus tree to.",
                ),
                "set_edit_targets",
            ),
            None,
            MenuItem(
                tr("menu.validate_tree", "Validate Tree"),
                app._validate_tree,
                hint("validate"),
                tr(
                    "menu.validate_tree.tip",
                    "Check for broken prerequisites, missing effects, and bad GFX"
                    " references.",
                ),
                "validate_tree",
            ),
            MenuItem(
                tr("menu.export_txt", "Export .txt"),
                app._export,
                hint("export"),
                tr(
                    "menu.export_txt.tip",
                    "Write HOI4-ready script to a .txt file for your mod folder.",
                ),
                "export_txt",
            ),
            MenuItem(
                tr("menu.export_mod", "Export to Mod"),
                lambda: app._export(to_mod=True),
                hint("export_mod"),
                tr(
                    "menu.export_mod.tip",
                    "Write directly into your loaded mod's national_focus folder.",
                ),
                "export_mod",
            ),
            None,
            MenuItem(
                tr("menu.tools", "Tools"),
                item_key="tools",
                submenu=(
                    MenuItem(
                        tr("menu.national_spirit_builder", "National Spirit Builder"),
                        app._national_spirit_wizard,
                        "",
                        tr(
                            "menu.national_spirit_builder.tip",
                            "Create ideas/spirits with a modifier editor and live HOI4"
                            " preview.",
                        ),
                        "national_spirit_builder",
                    ),
                    MenuItem(
                        tr("menu.dynamic_modifier", "Dynamic Modifier"),
                        app._dyn_mod_wizard,
                        "",
                        tr(
                            "menu.dynamic_modifier.tip",
                            "Build add_dynamic_modifier effects with variable-driven"
                            " scaling.",
                        ),
                        "dynamic_modifier",
                    ),
                    MenuItem(
                        tr("menu.decision_maker", "Decision Maker"),
                        app._decision_wizard,
                        "",
                        tr(
                            "menu.decision_maker.tip",
                            "Build decisions and decision categories with GFX placement"
                            " editor.",
                        ),
                        "decision_maker",
                    ),
                    MenuItem(
                        tr("menu.event_maker", "Event Maker"),
                        app._event_wizard,
                        "",
                        tr(
                            "menu.event_maker.tip",
                            "Build country_event / news_event blocks with options and"
                            " live preview.",
                        ),
                        "event_maker",
                    ),
                    MenuItem(
                        tr("menu.character_editor", "Character Editor"),
                        app._character_wizard,
                        "",
                        tr(
                            "menu.character_editor.tip",
                            "Create and edit character definitions, roles, portraits,"
                            " and traits.",
                        ),
                        "character_editor",
                    ),
                ),
            ),
            MenuItem(
                tr("menu.view", "View"),
                item_key="view",
                submenu=(
                    MenuItem(
                        tr("menu.toggle_grid", "Toggle Grid"),
                        app._toggle_grid,
                        hint("toggle_grid"),
                        tr(
                            "menu.toggle_grid.tip",
                            "Show or hide the background snap grid on the canvas.",
                        ),
                    ),
                    MenuItem(
                        tr("menu.toggle_minimap", "Toggle Minimap"),
                        app._toggle_minimap,
                        hint("toggle_minimap"),
                        tr(
                            "menu.toggle_minimap.tip",
                            "Show or hide the minimap overview in the bottom-right"
                            " corner.",
                        ),
                    ),
                    MenuItem(
                        tr("menu.toggle_focus_list", "Toggle Focus List"),
                        app._toggle_focus_list,
                        hint("toggle_focus_list"),
                        tr(
                            "menu.toggle_focus_list.tip",
                            "Collapse or expand the left-side focus list panel.",
                        ),
                    ),
                    MenuItem(
                        tr("menu.fit_all_focuses", "Fit All Focuses"),
                        app._fit_all,
                        hint("fit_all"),
                        tr(
                            "menu.fit_all_focuses.tip",
                            "Zoom and pan so every focus on the canvas is visible at"
                            " once.",
                        ),
                    ),
                ),
            ),
            None,
            MenuItem(
                tr("menu.settings_dots", "Settings..."),
                app._open_settings,
                hint("settings"),
                tr(
                    "menu.settings.tip",
                    "Configure mod path, GFX directories, MD detection, and UI"
                    " options.",
                ),
                "settings",
            ),
        ],
    )

    # ── IMPORT MENU ───────────────────────────────────────────
    _menu_btn(
        "import",
        tr("menu.import", "Import"),
        lambda: [
            MenuItem(
                tr("menu.import.focus_tree", "Focus Tree (.txt)..."),
                app._import_txt,
                "",
                tr(
                    "menu.import_txt.tip",
                    "Read an existing HOI4 focus tree .txt and populate the canvas.",
                ),
                "import_txt",
            ),
            MenuItem(
                tr("menu.import.drawio", "Draw.io Diagram..."),
                app._import_drawio,
                "",
                tr(
                    "menu.import_drawio.tip",
                    "Convert a Draw.io diagram into focus nodes and prerequisite"
                    " arrows.",
                ),
                "import_drawio",
            ),
        ],
    )

    # ── EDIT MENU ─────────────────────────────────────────────
    _menu_btn(
        "edit",
        tr("menu.edit", "Edit"),
        lambda: [
            MenuItem(
                tr("menu.undo", "Undo"),
                app._undo,
                hint("undo"),
                tr(
                    "menu.undo.tip",
                    "Revert the last canvas action (move, add, delete, edit).",
                ),
            ),
            MenuItem(
                tr("menu.redo", "Redo"),
                app._redo,
                hint("redo"),
                tr("menu.redo.tip", "Reapply the last change you undid."),
            ),
            None,
            MenuItem(
                tr("menu.duplicate_focus", "Duplicate Focus"),
                app._duplicate_focus,
                hint("duplicate"),
                tr(
                    "menu.duplicate_focus.tip",
                    "Copy the selected focus - gets a _copy suffix, shifted one column"
                    " right.",
                ),
            ),
            MenuItem(
                tr("menu.bulk_rename_prefix", "Bulk Rename Prefix"),
                app._bulk_rename_dialog,
                "",
                tr(
                    "menu.bulk_rename_prefix.tip",
                    "Replace a prefix in all focus IDs at once, and wherever the loaded"
                    " trees name them.",
                ),
            ),
            MenuItem(
                tr("menu.rename_everywhere", "Rename Focus Everywhere"),
                app._rename_focus_everywhere,
                "",
                tr(
                    "menu.rename_everywhere.tip",
                    "Rename the selected focus id here and in every mod file that names"
                    " it, after a preview.",
                ),
            ),
            None,
            MenuItem(
                tr("menu.select_all", "Select All"),
                app._select_all_focuses,
                hint("select_all"),
                tr(
                    "menu.select_all.tip",
                    "Enable multi-select and mark every focus on the canvas.",
                ),
            ),
            MenuItem(
                tr("menu.delete_selected", "Delete Selected"),
                app._delete_selected,
                hint("delete"),
                tr(
                    "menu.delete_selected.tip",
                    "Remove all multi-selected focuses after confirmation.",
                ),
            ),
            MenuItem(
                tr("toolbar.clear_all", "Clear All"),
                app._clear_all,
                "",
                tr(
                    "toolbar.clear_all.tip",
                    "Delete ALL focuses from the canvas.\nSave first!",
                ),
            ),
            None,
            MenuItem(
                tr("menu.search_focuses", "Search Focuses"),
                app._editor_chrome.search,
                hint("search"),
                tr(
                    "menu.search_focuses.tip",
                    "Jump to the sidebar search and filter the focus list.",
                ),
            ),
        ],
    )

    # ── HELP MENU ─────────────────────────────────────────────
    _menu_btn(
        "help",
        tr("menu.help", "Help"),
        lambda: [
            MenuItem(
                tr("menu.start_tutorial", "Start Tutorial"),
                tutorial_command,
                hint("tutorial"),
                tr(
                    "menu.start_tutorial.tip",
                    "Walk through the basic focus-tree workflow again.",
                ),
                "start_tutorial",
            ),
            MenuItem(
                tr("menu.keyboard_shortcuts", "Keyboard Shortcuts"),
                lambda: open_shortcuts_dialog(app),
                hint("shortcuts"),
                tr("menu.keyboard_shortcuts.tip", "List every keyboard shortcut."),
                "keyboard_shortcuts",
            ),
            MenuItem(
                tr("menu.documentation", "Documentation"),
                open_documentation,
                "",
                tr(
                    "menu.documentation.tip",
                    "Open the user guide in your web browser.",
                ),
            ),
        ],
    )

    # Right side of menu bar
    app._errlog_btn = tk.Button(
        menubar,
        text=tr("menu.error_log", "Log"),
        command=app._show_error_log,
        bg=theme.BG_DEEP,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
        relief="flat",
        padx=8,
        pady=0,
        cursor="hand2",
        bd=0,
        activebackground=theme.BG_CARD,
        activeforeground=theme.TEXT,
    )
    app._errlog_btn.pack(side="right", padx=4)
    Tooltip(
        app._errlog_btn,
        tr(
            "menu.error_log.tip",
            "View in-app error log.\nTurns red if any errors are caught during the"
            " session.",
        ),
    )
    app._menubar = menubar
    gear_icon = sidebar_icon(app, "nav_settings", 18, scale)
    app._settings_btn = tk.Button(
        menubar,
        image=gear_icon,
        command=app._open_settings,
        bg=theme.BG_DEEP,
        activebackground=theme.BG_HOVER,
        relief="flat",
        bd=0,
        padx=6,
        cursor="hand2",
        takefocus=True,
    )
    app._settings_btn.image = gear_icon  # type: ignore[attr-defined]
    app._settings_btn.pack(side="right", padx=2)
    Tooltip(app._settings_btn, tr("menu.settings_shortcut", "Settings (Ctrl+,)"))
    build_theme_picker(app, menubar).pack(side="right", padx=(8, 4))
    app._header_separator = tk.Frame(menubar, bg=theme.BORDER_G, width=1, height=16)
    app._header_separator.pack(side="right", padx=4)
    return controller


def build_status_notes(app, statusbar):
    """The hint and the mod summary, at the right of the status bar."""
    app._mod_lbl = tk.Label(
        statusbar,
        text=tr("status.no_mod_loaded", "No mod loaded"),
        bg=theme.BG_DEEP,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "italic"),
        padx=10,
    )
    app._mod_lbl.pack(side="right")
    app._mod_tip = Tooltip(app._mod_lbl, tr("status.no_mod_loaded", "No mod loaded"))
    tk.Frame(statusbar, bg=theme.BORDER_G, width=1).pack(side="right", fill="y")
    app._hint_lbl = tk.Label(
        statusbar,
        text=tr(
            "hint.canvas_controls",
            "Right-click canvas to place a focus  -  Ctrl+drag to pan  -  Scroll to"
            " zoom",
        ),
        bg=theme.BG_DEEP,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "italic"),
        anchor="e",
        padx=10,
    )
    app._hint_lbl.pack(side="right", fill="x", expand=True)


__all__ = ["MenuController", "build_menubar", "build_status_notes"]
