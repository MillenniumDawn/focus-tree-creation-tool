"""The script of one focus, to read or to edit, in a window and in the Code tab."""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox
from typing import Any

from hoi4cm.core.i18n import tr
from hoi4cm.models import Focus
from hoi4cm.script.merge import merge_versions
from hoi4cm.ui import theme
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.dialogs import mark_work_window, setup_dialog
from hoi4cm.ui.focus_editor import flush_pending_editor
from hoi4cm.ui.widgets import _safe_after

# Text tag, theme color, font style and what it colors. Later ones win.
_SYNTAX = (
    ("key", "BLUE_LIGHT", "bold", re.compile(r"^[ \t]*[a-z_]+(?= =)", re.MULTILINE)),
    ("number", "YELLOW", "normal", re.compile(r"=\s*-?\d[\d.]*")),
    ("brace", "TEXT_DIM", "normal", re.compile(r"[{}]")),
    ("name", "ORANGE", "normal", re.compile(r"=\s*[A-Z_]\w+")),
    ("comment", "GREEN", "italic", re.compile(r"#.*")),
)


def _apply_typed(app: Any, focus: Focus, shown: str, typed: str) -> bool:
    """Put the edits that made ``typed`` out of ``shown`` into the focus.

    What has changed in the focus since it was shown stays. False when the user has to
    correct the script first.
    """
    if typed.strip() == shown.strip():
        return True
    now = app._build_focus_code(focus)
    if now != shown:
        typed = merge_versions(now, shown, typed) or typed
    return app._apply_focus_code(focus, typed)


class FocusCodeWindow:
    """Shows the script of a focus, and takes edits to it back into the tree.

    The window stays open while the user works on. It looks the focus up again for
    every step, because undo and redo put a new object in its place.
    """

    def __init__(self, app: Any, focus: Focus) -> None:
        self.app = app
        self._focus_id = focus.id
        # A focus of the next tree can have the same id.
        self._document = app.focuses
        self._loads = app.focuses.loads
        self._editing = False
        # The script as it was put into the window.
        self._shown = ""
        self.win = tk.Toplevel(app)
        self.win.configure(bg=theme.BG_DARK)
        setup_dialog(self.win, app, 680, 580, modal=False, escape=False)
        self.win.bind("<Escape>", self._escape)
        self.win.protocol("WM_DELETE_WINDOW", self._close)
        mark_work_window(self.win, of_project=True)
        self._build_header()
        self._build_buttons()
        self._build_text()
        self._set_editing(False)
        self._show(focus)

    def _escape(self, _event: object) -> None:
        """Close the window, but never throw away code that is being edited."""
        if not self._editing:
            self.win.destroy()

    def _close(self) -> None:
        """Close the window. The user decides about edits that aren't applied yet."""
        edited = self.text.get("1.0", "end").strip() != self._shown.strip()
        if self._editing and edited:
            apply = messagebox.askyesnocancel(
                tr("focus_code.title", "View Code"),
                tr(
                    "focus_code.apply_before_closing",
                    "Your changes to this code are not applied yet.\n\n"
                    "Apply them before closing?",
                ),
                parent=self.win,
            )
            if apply:
                self._edit_or_apply()
            if apply is None or (apply and self._editing):
                return
        self.win.destroy()

    def _build_header(self) -> None:
        header = tk.Frame(self.win, bg=theme.BG_PANEL, pady=6)
        header.pack(fill="x")
        self._name = tk.Label(
            header,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11, "bold"),
        )
        self._name.pack(side="left", padx=6)
        tk.Button(
            header,
            text="✕",
            command=self._close,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 10),
            relief="flat",
            cursor="hand2",
            activebackground=theme.BORDER_G,
        ).pack(side="right", padx=8)

    def _build_buttons(self) -> None:
        row = tk.Frame(self.win, bg=theme.BG_PANEL, pady=4)
        row.pack(fill="x", padx=8)
        self._copy_button = self._button(row, tr("common.copy", "Copy"), self._copy)
        self._copy_button.config(fg=theme.BLUE)
        self._copy_button.pack(side="left", padx=(0, 4))
        self._edit_button = self._button(row, "", self._edit_or_apply)
        self._edit_button.pack(side="left", padx=(0, 4))
        # Only shown in edit mode.
        self._discard_button = tk.Button(
            row,
            text=tr("focus_code.discard", "Discard"),
            command=self._discard,
            bg=theme.RED_BG,
            fg=theme.RED_LIGHT,
            font=(theme.UI_FONT, 9),
            relief="flat",
            padx=8,
            pady=3,
            cursor="hand2",
        )
        self._mode = tk.Label(
            row,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
        )
        self._mode.pack(side="right", padx=4)

    @staticmethod
    def _button(row: tk.Frame, text: str, command: Callable[[], None]) -> tk.Button:
        return tk.Button(
            row,
            text=text,
            command=command,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 9, "bold"),
            relief="flat",
            padx=8,
            pady=3,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )

    def _build_text(self) -> None:
        frame = tk.Frame(self.win, bg=theme.BG_PANEL)
        frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.text = tk.Text(
            frame,
            bg=theme.BG_DARK,
            fg=theme.TEXT_SOFT,
            font=(theme.MONO_FONT, 10),
            relief="flat",
            highlightbackground=theme.BLUE,
            highlightcolor=theme.BLUE,
            wrap="none",
            insertbackground=theme.BLUE_LIGHT,
            selectbackground=theme.FC_SEL,
        )
        vertical = ThemedScrollbar(frame, command=self.text.yview)
        horizontal = ThemedScrollbar(
            frame, orient="horizontal", command=self.text.xview
        )
        self.text.config(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        self.text.pack(fill="both", expand=True)
        for tag, color, style, _pattern in _SYNTAX:
            self.text.tag_configure(
                tag, foreground=getattr(theme, color), font=(theme.MONO_FONT, 10, style)
            )

    def _current_focus(self) -> Focus | None:
        """The focus as the tree has it now. Tells the user when it is gone."""
        focus = None
        focuses = self.app.focuses
        if focuses is self._document and focuses.loads == self._loads:
            focus = focuses.get(self._focus_id)
        if focus is None:
            messagebox.showwarning(
                tr("focus_code.title", "View Code"),
                tr(
                    "focus_code.focus_gone",
                    "This focus was deleted, or its tree is no longer open.",
                ),
                parent=self.win,
            )
        return focus

    def _show(self, focus: Focus) -> None:
        """Show the script the focus has now."""
        self.win.title(
            tr("focus_code.window_title", "Focus Code - {focus}", focus=focus.name)
        )
        self._name.config(text=f"  📄  {focus.name}")
        code = self._shown = self.app._build_focus_code(focus)
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", code)
        for tag, _color, _style, pattern in _SYNTAX:
            for match in pattern.finditer(code):
                self.text.tag_add(tag, *(f"1.0+{end}c" for end in match.span()))
        self.text.config(state="normal" if self._editing else "disabled")

    def _set_editing(self, editing: bool) -> None:
        self._editing = editing
        self.text.config(highlightthickness=1 if editing else 0)
        if editing:
            self._edit_button.config(
                text=tr("focus_code.apply_changes", "Apply Changes"),
                bg=theme.GREEN_BG,
                fg=theme.GREEN_LIGHT,
            )
            self._discard_button.pack(side="left", padx=4)
            self._mode.config(
                text=tr(
                    "focus_code.edit_mode", "Edit mode - changes apply to this focus"
                )
            )
        else:
            self._edit_button.config(
                text=tr("focus_code.edit_code", "Edit Code"),
                bg=theme.BG_PANEL,
                fg=theme.TEXT,
            )
            self._discard_button.pack_forget()
            self._mode.config(
                text=tr("focus_code.read_only", "Read-only - press Edit to modify")
            )

    def _edit_or_apply(self) -> None:
        # The form can hold edits to this focus that it has not saved yet.
        if not flush_pending_editor(self.app):
            return
        focus = self._current_focus()
        if focus is None:
            return
        if self._editing:
            typed = self.text.get("1.0", "end").strip()
            if not _apply_typed(self.app, focus, self._shown, typed):
                return  # Stay in edit mode, so the user can correct the code.
        self._set_editing(not self._editing)
        self._show(focus)

    def _discard(self) -> None:
        focus = self._current_focus()
        if focus is not None:
            self._set_editing(False)
            self._show(focus)

    def _copy(self) -> None:
        self.win.clipboard_clear()
        self.win.clipboard_append(self.text.get("1.0", "end-1c"))
        self._copy_button.config(text=tr("common.copied", "Copied!"))
        _safe_after(
            self.win,
            1600,
            lambda: self._copy_button.config(text=tr("common.copy", "Copy")),
        )


class CodeTab:
    """The Code tab of the form, with the script of the selected focus.

    It follows the focus until the user presses **Edit**. From then on the text is the
    user's, until **Lock** or leaving the focus puts the edits into it.
    """

    def __init__(self, app: Any, parent: tk.Frame) -> None:
        self.app = app
        self.editing = False
        # The script as it was put into the tab, and of which focus and revision it is.
        self._shown = ""
        self._focus_id: int | None = None
        self._revision = -1
        self._build(parent)
        self._set_editing(False)

    def _build(self, parent: tk.Frame) -> None:
        outer = tk.Frame(parent, bg=theme.BG_DARK)
        outer.pack(fill="both", expand=True)
        header = tk.Frame(outer, bg=theme.BG_DARK)
        header.pack(fill="x", padx=8, pady=(6, 2))
        self.edit_button = self._button(header, "", self._edit_or_lock)
        self.edit_button.pack(side="right", padx=2)
        self._mode = tk.Label(
            header, bg=theme.BG_DARK, font=(theme.UI_FONT, 7, "italic")
        )
        self._mode.pack(side="right")
        copy = self._button(header, tr("common.copy", "Copy"), self._copy)
        copy.pack(side="right", padx=2)
        scrollbar = ThemedScrollbar(outer, orient="vertical")
        scrollbar.pack(side="right", fill="y", padx=(0, 4))
        self.text = tk.Text(
            outer,
            fg=theme.GREEN_PALE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            highlightthickness=1,
            wrap="none",
            yscrollcommand=scrollbar.set,
        )
        scrollbar.config(command=self.text.yview)
        self.text.pack(fill="both", expand=True, padx=(8, 0), pady=(0, 8))

    @staticmethod
    def _button(row: tk.Frame, text: str, command: Callable[[], None]) -> tk.Button:
        return tk.Button(
            row,
            text=text,
            command=command,
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            relief="flat",
            font=(theme.UI_FONT, 8, "bold"),
            padx=8,
            pady=2,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )

    def _set_editing(self, editing: bool) -> None:
        self.editing = editing
        if editing:
            self.text.config(
                state="normal",
                bg=theme.GREEN_BG_DIM,
                highlightbackground=theme.GREEN_LIGHT,
            )
            self.edit_button.config(
                text=tr("common.lock", "Lock"),
                fg=theme.GREEN_LIGHT,
                bg=theme.GREEN_BG_DIM,
            )
            self._mode.config(
                text=tr("common.editing", "editing..."), fg=theme.GREEN_LIGHT
            )
        else:
            self.text.config(
                state="disabled",
                bg=theme.BG_DEEP,
                highlightbackground=theme.BORDER_G,
            )
            self.edit_button.config(
                text=tr("common.edit", "Edit"), fg=theme.TEXT_DIM, bg=theme.BG_CARD
            )
            self._mode.config(text=tr("common.live", "live"), fg=theme.TEXT_DIM)

    def open(self) -> None:
        """Called when the user goes to the tab. The other tabs can have edits."""
        if not self.editing:
            flush_pending_editor(self.app, quiet=True)

    def follow(self) -> None:
        """Show the script again if the tree has changed since the last time."""
        if self._revision != self.app.focuses.content_revision:
            self.refresh()

    def refresh(self) -> None:
        """Show the script of the selected focus, unless the user is editing it."""
        focus = self.app.selected
        if focus is None or self.editing:
            return
        self._revision = self.app.focuses.content_revision
        self._shown = self.app._build_focus_code(focus)
        if self.text.get("1.0", "end-1c") == self._shown:
            return
        top = self.text.yview()[0] if focus.id == self._focus_id else 0.0
        self._focus_id = focus.id
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", self._shown)
        self.text.config(state="disabled")
        self.text.yview_moveto(top)

    def edited(self) -> bool:
        """Whether there are edits that the focus doesn't have yet."""
        typed = self.text.get("1.0", "end").strip()
        return self.editing and typed != self._shown.strip()

    def _edit_or_lock(self) -> None:
        editing = self.editing
        # Saves and shows what was typed on the other tabs, and locks an open script.
        if flush_pending_editor(self.app) and not editing:
            self._set_editing(True)

    def lock(self) -> bool:
        """Put the edits into the focus. False when the user has to correct them."""
        if self.editing:
            typed = self.text.get("1.0", "end").strip()
            if not _apply_typed(self.app, self.app.selected, self._shown, typed):
                return False
            self.discard()
        return True

    def discard(self) -> None:
        """Lock the tab, and drop the edits that it still has."""
        self._set_editing(False)
        self.refresh()

    def _copy(self) -> None:
        self.app.clipboard_clear()
        self.app.clipboard_append(self.text.get("1.0", "end").strip())


__all__ = ["CodeTab", "FocusCodeWindow"]
