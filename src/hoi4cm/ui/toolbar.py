"""Content navigation, project actions, and focus canvas tools."""

import os
import tkinter as tk

from hoi4cm.core.i18n import tr
from hoi4cm.ui import theme
from hoi4cm.ui.editor_chrome import EditorChrome
from hoi4cm.ui.widgets import Tooltip

# Prototype switch for the two header layouts under review.
HEADER = os.environ.get("HOI4CM_HEADER", "1")


def build_toolbar_row2(app, toolbar):
    """Put the project actions and editor status in the menu bar row.

    One header row: menus and the page title on the left, then save and
    validation state; Save, Validate and Export sit beside the theme picker,
    the Settings gear and the log on the right.
    """
    del toolbar  # everything lands in the menu bar built just before
    app._editor_chrome = EditorChrome(app)
    bar = app._menubar
    background = theme.BG_DEEP

    def button(label, command, bg):
        widget = app._mk_btn(bar, label, command, bg=bg, padx=8, pady=1)
        widget.configure(
            takefocus=True, highlightcolor=theme.BLUE, highlightthickness=2
        )
        return widget

    actions = (
        button(tr("menu.save_project", "Save Project"), app._save, theme.BLUE_BG),
        button(tr("toolbar.validate", "Validate"), app._validate_tree, theme.BG_CARD),
        button(tr("toolbar.export", "Export"), app._export, theme.BG_CARD),
    )
    # Right-packed widgets fill from the edge inward, so each goes in just
    # after the separator to read Save, Validate, Export from left to right.
    for widget in actions:
        if HEADER == "2":  # option 2: they lead the tool bar instead
            widget.destroy()
            continue
        widget.pack(side="right", padx=2, pady=3, after=app._header_separator)
    tk.Frame(bar, bg=theme.BORDER_G, width=1, height=18).pack(side="left", padx=8)
    app._editor_context_lbl = tk.Label(
        bar,
        text=tr("nav.focus_trees", "Focus Trees"),
        bg=background,
        fg=theme.TEXT,
        padx=4,
        font=(theme.UI_FONT, 10, "bold"),
    )
    app._editor_context_lbl.pack(side="left")
    app._editor_save_lbl = tk.Label(
        bar, text=tr("editor.saved", "Saved"), bg=background, fg=theme.TEXT_DIM
    )
    app._editor_save_lbl.pack(side="left", padx=(12, 0))
    app._editor_validation_lbl = tk.Label(
        bar,
        text=tr("editor.validation.not_run", "Validation: not run"),
        bg=background,
        fg=theme.TEXT_DIM,
        padx=8,
    )
    app._editor_validation_lbl.pack(side="left")
    _fit_header(
        bar,
        (
            app._editor_validation_lbl,
            app._editor_save_lbl,
            app._editor_context_lbl,
        ),
    )


def _fit_header(bar, optional):
    """Hide *optional* labels, first one first, while the row is too narrow.

    Pack would otherwise clip the last-packed label mid-word and let the next
    one paint over it.
    """
    pack_info = {
        widget: {k: v for k, v in widget.pack_info().items() if k != "in"}
        for widget in optional
    }
    pending = None

    def width(widget):
        info = pack_info.get(widget) or widget.pack_info()
        padx = info.get("padx", 0)
        if not isinstance(padx, tuple | list):
            padx = (padx, padx)
        return widget.winfo_reqwidth() + sum(int(p) for p in padx)

    def fit():
        nonlocal pending
        pending = None
        fixed = sum(
            width(child)
            for child in bar.winfo_children()
            if child.winfo_manager() == "pack" and child not in pack_info
        )
        room = bar.winfo_width() - fixed
        keep = list(optional)
        while keep and sum(width(widget) for widget in keep) > room:
            keep.pop(0)
        if {w for w in optional if w.winfo_manager()} == set(keep):
            return
        for widget in reversed(optional):
            widget.pack_forget()
        for widget in reversed(optional):
            if widget in keep:
                widget.pack(**pack_info[widget])

    def schedule(_event=None):
        nonlocal pending
        if pending is None:
            pending = bar.after_idle(fit)

    bar.bind("<Configure>", schedule, add="+")
    for widget in optional:
        widget.bind("<Configure>", schedule, add="+")


def build_canvas_toolbar(app, toolbar):
    """Keep canvas tools beside the project sidebar."""
    background = theme.BG_DEEP
    chrome = app._editor_chrome

    def row():
        frame = tk.Frame(toolbar, bg=background)
        frame.pack(fill="x")
        return frame

    def button(parent, label, command, *, bg=theme.BG_CARD, fg=theme.TEXT, tip=None):
        widget = app._mk_btn(parent, label, command, bg=bg, fg=fg, padx=8, pady=3)
        widget.configure(
            takefocus=True, highlightcolor=theme.BLUE, highlightthickness=2
        )
        widget.pack(side="left", padx=2, pady=3)
        if tip:
            Tooltip(widget, tip)
        return widget

    def separator(parent):
        widget = tk.Frame(parent, bg=theme.BORDER_G, width=1, height=20)
        widget.pack(side="left", padx=5)
        return widget

    tools = row()
    if HEADER == "2":
        _document_group(app, tools, button, separator, background)
    app._add_focus_btn = button(
        tools,
        tr("toolbar.add_focus", "+ Focus"),
        app._add_focus,
        bg=theme.BLUE_BG,
        tip=tr(
            "toolbar.add_focus.tip", "Add a new focus.\nAlso: right-click the canvas."
        ),
    )
    app._prereq_btn = button(
        tools,
        tr("toolbar.prereq", "Prereq"),
        app._pick_prereq,
        tip=tr(
            "toolbar.prereq.tip", "Open the prerequisite picker for the selected focus."
        ),
    )
    app._mutex_btn = button(
        tools,
        tr("toolbar.mutex", "Mutex"),
        app._toggle_mutex,
        fg=theme.ORANGE,
        tip=tr("toolbar.mutex.tip", "Draw a mutually exclusive link."),
    )
    separator(tools)
    if HEADER != "2":  # option 2: the sidebar's search box, or Ctrl+F
        button(
            tools,
            tr("toolbar.search_focuses", "Search Focuses"),
            chrome.search,
            tip=tr(
                "toolbar.search_focuses.tip",
                "Open the focus list and search by focus ID or name.",
            ),
        )
    button(tools, tr("toolbar.reveal_selected", "Reveal Selected"), chrome.reveal)
    app._focus_actions_btn = button(
        tools, tr("toolbar.focus_actions", "Focus Actions"), chrome.actions
    )
    separator(tools)
    button(
        tools,
        tr("toolbar.tree_settings", "Tree Settings"),
        lambda: app._focus_editor.open_tree_settings(),
    )

    separator(tools)
    view = tools
    button(view, tr("toolbar.fit", "Fit"), app._fit_all)
    button(
        view,
        "−",
        lambda: chrome.zoom(1 / 1.2),
        tip=tr("toolbar.zoom_out", "Zoom out"),
    )
    app._editor_zoom_lbl = tk.Label(
        view, text="100%", width=5, bg=background, fg=theme.TEXT
    )
    app._editor_zoom_lbl.pack(side="left")
    button(view, "+", lambda: chrome.zoom(1.2), tip=tr("toolbar.zoom_in", "Zoom in"))
    separator(view)
    app._msel_btn = button(
        view,
        tr("toolbar.multi", "Multi"),
        app._toggle_multisel,
        bg=theme.BG_CARD,
        tip=tr(
            "toolbar.multi.tip",
            "Toggle multi-select mode.\nCtrl+click focuses, then Delete.",
        ),
    )
    if HEADER != "2":  # option 2: Edit > Delete Selected and Clear All
        button(
            view,
            tr("toolbar.delete_selected", "Del Selected"),
            app._delete_selected,
            fg=theme.RED_LIGHT,
            tip=tr("toolbar.delete_selected.tip", "Delete all selected focuses."),
        )
        button(
            view,
            tr("toolbar.clear_all", "Clear All"),
            app._clear_all,
            fg=theme.RED,
            tip=tr(
                "toolbar.clear_all.tip",
                "Delete ALL focuses from the canvas.\nSave first!",
            ),
        )
    app._coord_lbl = tk.Label(
        app._statusbar,
        text="  x=0  y=0  ",
        bg=theme.BG_DEEP,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        padx=4,
    )
    app._coord_lbl.pack(side="left", padx=4)
    Tooltip(app._coord_lbl, f"{tr('toolbar.cursor', 'Cursor:')} x / y")
    _wrap_commands(app, tools)


def _document_group(app, bar, button, separator, background):
    """Option 2: the document actions lead the tool bar."""
    del background
    button(bar, tr("menu.save_project", "Save Project"), app._save, bg=theme.BLUE_BG)
    button(bar, tr("toolbar.validate", "Validate"), app._validate_tree)
    button(bar, tr("toolbar.export", "Export"), app._export)
    separator(bar)


def _wrap_commands(app, frame):
    """Wrap real controls at narrow widths, preserving keyboard access."""
    widgets = frame.winfo_children()

    previous = None
    frame.pack_propagate(False)

    def reflow(event=None):
        nonlocal previous
        signature = frame.winfo_width()
        if signature == previous:
            return
        previous = signature
        x, y, height = 3, 3, 0
        for widget in widgets:
            widget.pack_forget()
            widget.place_forget()
            width = widget.winfo_reqwidth()
            if x > 3 and x + width + 3 > frame.winfo_width():
                x, y, height = 3, y + height + 6, 0
            widget.place(x=x, y=y)
            x += width + 6
            height = max(height, widget.winfo_reqheight())
        frame.configure(height=y + height + 3)

    frame.bind("<Configure>", reflow)
    app._refresh_canvas_commands = reflow


__all__ = ["build_canvas_toolbar", "build_toolbar_row2"]
