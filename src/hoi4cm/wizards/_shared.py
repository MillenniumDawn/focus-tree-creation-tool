"""Module-level state shared between the wizard modules.

Keeping it here means no wizard imports another, and the App has one place to
clear caches when a mod is reloaded.
"""

import tkinter as tk
from tkinter import messagebox

from hoi4cm.core import tr
from hoi4cm.mod import notifying_workspace_files
from hoi4cm.ui import theme
from hoi4cm.ui.chrome_style import ThemedScrollbar

# ── Shared widget-read helpers ────────────────────────────────────
# Small ``.get()`` adapters used by the ``collect_*_state`` helpers so
# the ``_generators`` never see a Tk widget and can be tested without one.
# Each accepts duck-typed fakes in tests (``hasattr(.get)``) and real
# ``tk.StringVar``/``tk.Text`` in the dialogs.


def svar_get(var, default=""):
    """Return ``var.get()`` coerced to ``str``, or ``default`` if missing/broken."""
    if var is None or not hasattr(var, "get"):
        return default
    try:
        val = var.get()
        return val if isinstance(val, str) else str(val)
    except Exception:
        return default


def text_get(widget, default=""):
    """Return ``widget.get("1.0", "end")`` stripped, with ``StringVar`` fallback."""
    if widget is None or not hasattr(widget, "get"):
        return default
    try:
        val = widget.get("1.0", "end")
    except TypeError:
        try:
            val = widget.get()
        except Exception:
            return default
    except Exception:
        return default
    if isinstance(val, str):
        return val.strip()
    return str(val).strip()


# ── Shared list-dialog helpers ────────────────────────────────────


def make_scrolled_listbox(parent, **options):
    """Pack a themed ``Listbox`` and its vertical scrollbar into ``parent``.

    ``options`` override the listbox defaults (``selectmode``, ``font``, ...).
    """
    config = {
        "bg": theme.BG_CARD,
        "fg": theme.TEXT,
        "selectbackground": theme.SEL_BG,
        "selectforeground": theme.TEXT,
        "font": (theme.MONO_FONT, 10),
        "relief": "flat",
        "highlightthickness": 1,
        "highlightbackground": theme.BORDER_G,
        "activestyle": "none",
        **options,
    }
    listbox = tk.Listbox(parent, **config)
    scrollbar = ThemedScrollbar(parent, orient="vertical", command=listbox.yview)
    listbox.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    listbox.pack(side="left", fill="both", expand=True)
    return listbox


def pack_action_footer(dlg, action_text, action_command):
    """Pack a footer with a green action button (left) and Cancel (right)."""
    footer = tk.Frame(dlg, bg=theme.BG_DARK, pady=6)
    footer.pack(fill="x")
    tk.Button(
        footer,
        text=action_text,
        command=action_command,
        bg=theme.GREEN_BG,
        fg=theme.GREEN_LIGHT,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=16,
        pady=5,
        cursor="hand2",
    ).pack(side="left", padx=10)
    tk.Button(
        footer,
        text=tr("common.cancel", "Cancel"),
        command=dlg.destroy,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 10),
        padx=12,
        pady=5,
        cursor="hand2",
    ).pack(side="right", padx=10)
    return footer


def format_save_summary(saved, warnings, errs):
    """Return the "Saved to Mod" message body, skipping empty sections."""
    sections = [
        f"{title}:\n" + "\n".join(lines)
        for title, lines in (("Saved", saved), ("Notes", warnings), ("Errors", errs))
        if lines
    ]
    return "\n\n".join(sections) or "Nothing to save."


def show_save_summary(win, saved, warnings, errs):
    """Tell the user what a save wrote to the mod, or why it didn't."""
    title = tr("dialog.saved_to_mod.title", "Saved to Mod")
    show = messagebox.showinfo
    if errs and not saved:
        title = tr("dialog.save_error.title", "Save Error")
        show = messagebox.showerror
    show(title, format_save_summary(saved, warnings, errs), parent=win)


# ── App-owned image caches ────────────────────────────────────────


class WizardImageCaches:
    """The image caches of one App's open wizard windows.

    The decision wizard registers each window's preview dict in
    ``window_caches`` and must release it when the window is destroyed, so
    closed windows stop keeping PhotoImages alive and repeated opens do not
    grow any retained registry.
    """

    def __init__(self) -> None:
        self.window_caches: list[dict] = []

    def register_window_cache(self, cache: dict) -> None:
        """Start tracking a wizard window's preview cache."""
        self.window_caches.append(cache)

    def release_window_cache(self, cache: dict) -> None:
        """Untrack a closed window's preview cache and drop its images.

        Matching is by identity: two empty dicts are different windows'
        caches, so an equal dict must never be released instead.
        """
        for index, tracked in enumerate(self.window_caches):
            if tracked is cache:
                del self.window_caches[index]
                break
        cache.clear()

    def clear(self) -> None:
        """Invalidate every cache on mod reload; registration is kept."""
        for cache in self.window_caches:
            cache.clear()


__all__ = [
    "WizardImageCaches",
    "format_save_summary",
    "make_scrolled_listbox",
    "notifying_workspace_files",
    "pack_action_footer",
    "show_save_summary",
    "svar_get",
    "text_get",
]
