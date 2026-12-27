"""Shared two-pane layout and output controls for the authoring wizards."""

from __future__ import annotations

import tkinter as tk
import traceback
from collections.abc import Callable
from tkinter import ttk
from typing import Literal

from hoi4cm.core import add_error, get_logger, tr
from hoi4cm.ui import report_error, theme
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.dialogs import mark_work_window, place_over
from hoi4cm.ui.toolbar import wrap_commands
from hoi4cm.ui.widgets import Tooltip

_log = get_logger("wizard_preview")


def on_text_change(widget: tk.Text, callback: Callable[[], None]) -> None:
    """Include paste and picker insertions, not only key releases."""

    def changed(_event):
        if widget.edit_modified():
            widget.edit_modified(False)
            callback()

    widget.edit_modified(False)
    widget.bind("<<Modified>>", changed, add="+")


def bind_click(row: tk.Misc, command: Callable[[tk.Event[tk.Misc]], object]) -> None:
    """Run `command` on a click anywhere in `row`, apart from its buttons.

    Tk gives a click to the widget under the pointer only, not to its parents."""
    if isinstance(row, tk.Button):
        return
    row.bind("<Button-1>", command)
    for child in row.winfo_children():
        bind_click(child, command)


def scrolling_form(parent: tk.Frame) -> tuple[tk.Canvas, tk.Frame]:
    """Fit the form to its viewport and scroll only under the pointer."""
    canvas = tk.Canvas(parent, bg=theme.BG_PANEL, highlightthickness=0)
    bar = ThemedScrollbar(parent, command=canvas.yview)
    form = tk.Frame(canvas, bg=theme.BG_PANEL)
    window = canvas.create_window(0, 0, window=form, anchor="nw")
    canvas.configure(yscrollcommand=bar.set)
    form.bind("<Configure>", lambda e: canvas.config(scrollregion=canvas.bbox("all")))

    def resize(event):
        canvas.itemconfigure(window, width=event.width)
        for child in form.winfo_children():
            if isinstance(child, (tk.Label, tk.Radiobutton)):
                child.configure(wraplength=max(event.width - 60, 120))

    def wheel(event):
        widget = event.widget
        if widget is not canvas and not str(widget).startswith(f"{canvas}."):
            return None
        if isinstance(widget, (tk.Listbox, ttk.Combobox)):
            return None
        if isinstance(widget, tk.Text) and widget.yview() != (0.0, 1.0):
            return None
        if canvas.yview() == (0.0, 1.0):
            return None
        up = event.num == 4 or event.delta > 0
        canvas.yview_scroll(-1 if up else 1, "units")
        return "break"

    canvas.bind("<Configure>", resize)
    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        parent.winfo_toplevel().bind(sequence, wheel, add="+")
    bar.pack(side="right", fill="y")
    canvas.pack(fill="both", expand=True)
    return canvas, form


def _split(
    parent: tk.Misc, orientation: Literal["horizontal", "vertical"]
) -> tk.PanedWindow:
    return tk.PanedWindow(
        parent,
        orient=orientation,
        bg=theme.BORDER_G,
        sashwidth=5,
        sashrelief="flat",
        handlesize=0,
    )


def button(
    parent,
    text,
    command,
    fg=None,
    *,
    side: Literal["left", "right"] = "left",
    primary=False,
):
    control = tk.Button(
        parent,
        text=text,
        command=command,
        bg=theme.GREEN_BG if primary else theme.BG_CARD,
        fg=theme.ON_ACCENT if primary else fg or theme.TEXT,
        activebackground=theme.BORDER_G,
        activeforeground=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9, "bold" if primary else "normal"),
        cursor="hand2",
        padx=10,
        pady=5,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    control.pack(side=side, padx=3)
    return control


def badge(
    parent,
    text,
    fg,
    bg,
    border,
    *,
    padx=(0, 3),
    pady=1,
    font=None,
    inset: tuple[int, int] = (4, 0),
):
    """A small bordered label, packed at the left of its row."""
    frame = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=border)
    frame.pack(side="left", padx=padx, pady=pady)
    tk.Label(
        frame,
        text=text,
        bg=bg,
        fg=fg,
        font=font or (theme.UI_FONT, 8),
        padx=inset[0],
        pady=inset[1],
    ).pack()


# Where the user left each wizard's record/properties sash, for this session.
_RECORD_SHARE: dict[str, float] = {}


def _remember_share(panes: tk.PanedWindow, title: str) -> None:
    total = panes.winfo_height()
    if total > 1:
        _RECORD_SHARE[title] = panes.sash_coord(0)[1] / total


class WizardLayout:
    """Keep the action bar visible even when the form is taller than the screen."""

    def __init__(self, win: tk.Toplevel, title: str, *, properties: str = "") -> None:
        self.win = win
        win.configure(bg=theme.BG_DARK)
        width = min(1120, win.winfo_screenwidth() - 40)
        height = min(800, win.winfo_screenheight() - 80)
        place_over(win, win.master, width, height)
        win.minsize(800, 460)
        self.footer = tk.Frame(win, name="actions", bg=theme.BG_DARK)
        self.footer.pack(side="bottom", fill="x", padx=9, pady=8)
        self.status = tk.Label(
            self.footer, bg=theme.BG_DARK, fg=theme.TEXT_DIM, font=(theme.UI_FONT, 9)
        )
        self.header = tk.Frame(win, bg=theme.BG_DARK)
        self.header.pack(fill="x", padx=9, pady=6)
        tk.Label(
            self.header,
            text=title,
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11, "bold"),
            pady=5,
        ).pack(side="left", padx=(3, 12))
        body = _split(win, "horizontal")
        body.pack(fill="both", expand=True)
        left = tk.Frame(body, bg=theme.BG_PANEL)
        self.preview = tk.Frame(body, bg=theme.BG_DARK)
        body.add(left, minsize=340, width=520, stretch="always")
        body.add(self.preview, minsize=300, width=500, stretch="always")
        if properties:
            panes = _split(left, "vertical")
            panes.pack(fill="both", expand=True)
            self.records = tk.Frame(panes, bg=theme.BG_PANEL)
            left = tk.Frame(panes, bg=theme.BG_PANEL)
            # The record list takes half the column, or the share the user last
            # gave it, and keeps that share at every size (#567).
            share = _RECORD_SHARE.get(title, 0.5)
            panes.add(
                self.records,
                minsize=160,
                height=max(160, int((height - 140) * share)),
                stretch="always",
            )
            panes.add(left, minsize=140, stretch="always")
            panes.bind(
                "<ButtonRelease-1>",
                lambda _event: _remember_share(panes, title),
                add="+",
            )

            def place_sash():
                if panes.winfo_exists() and panes.winfo_height() > 1:
                    share = _RECORD_SHARE.get(title, 0.5)
                    panes.sash_place(0, 0, int(panes.winfo_height() * share))

            # On every resize, since macOS reports interim heights first. When
            # idle, since Tk moves the sash itself after a <Configure>. On the
            # root, so closing the window leaves no dead callback behind.
            root = panes.nametowidget(".")
            panes.bind("<Configure>", lambda _e: root.after_idle(place_sash), add="+")
            self.heading = tk.Label(
                left,
                text=properties,
                bg=theme.BG_DARK,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 9, "bold"),
                anchor="w",
                pady=6,
            )
            self.heading.pack(fill="x")
        self.canvas, self.form = scrolling_form(left)

    def actions(
        self,
        *,
        save: Callable[[], object],
        save_hint: str,
        generate: Callable[[], str],
        close: Callable[[], None],
        may_stay: bool = False,
    ) -> None:
        """Add the buttons at the bottom. ``may_stay`` is for ``mark_work_window``."""

        def copy_output():
            text = generate()
            if text:
                self.win.clipboard_clear()
                self.win.clipboard_append(text)
                self.status.configure(text=tr("common.copied", "Copied!"))

        wrap_commands(self.header)
        self.win.protocol("WM_DELETE_WINDOW", close)
        mark_work_window(self.win, may_stay=may_stay)
        button(self.footer, tr("common.close", "Close"), close, side="right")
        generate_button = button(
            self.footer, tr("common.generate", "Generate"), copy_output, side="right"
        )
        Tooltip(generate_button, tr("common.copy_to_clipboard", "Copy to Clipboard"))
        save_button = button(
            self.footer, tr("common.save", "Save"), save, side="right", primary=True
        )
        Tooltip(save_button, save_hint)
        self.status.pack(side="right", padx=8)


def record_list_head(
    parent: tk.Frame, title: str, on_search: Callable[[], object]
) -> tk.StringVar:
    """The title and search box above a list of records. Returns the search text."""
    tk.Label(
        parent,
        text=title,
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        anchor="w",
        pady=6,
    ).pack(fill="x")
    tk.Frame(parent, bg=theme.BORDER_G, height=1).pack(fill="x")
    query = tk.StringVar(parent)
    query.trace_add("write", lambda *_: on_search())
    row = tk.Frame(parent, bg=theme.BG_PANEL)
    row.pack(fill="x", padx=4, pady=3)
    tk.Label(
        row,
        text="🔍",
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left", padx=(2, 0))
    tk.Entry(
        row,
        textvariable=query,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        relief="flat",
        font=(theme.UI_FONT, 9),
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(side="left", fill="x", expand=True, ipady=3, padx=4)
    tk.Button(
        row,
        text="✕",
        command=lambda: query.set(""),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=2,
    ).pack(side="left")
    tk.Frame(parent, bg=theme.BORDER_G, height=1).pack(fill="x")
    return query


def script_preview(
    parent: tk.Frame,
    *,
    editable: bool = False,
    on_scroll: Callable[[], object] | None = None,
) -> tk.Text:
    """A script viewport with both scrollbars, including for long unwrapped lines.

    ``on_scroll`` is called whenever it shows other lines.
    """
    frame = tk.Frame(parent, bg=theme.BG_DARK)
    frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
    text = tk.Text(
        frame,
        bg=theme.BG_DARK,
        fg=theme.GREEN_PALE,
        insertbackground=theme.TEXT,
        font=(theme.MONO_FONT, 9),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
        wrap="none",
        undo=editable,
        state="normal" if editable else "disabled",
    )
    vertical = ThemedScrollbar(frame, command=text.yview)
    horizontal = ThemedScrollbar(frame, orient="horizontal", command=text.xview)

    def scrolled(first: float, last: float) -> None:
        vertical.set(first, last)
        if on_scroll:
            on_scroll()

    text.configure(yscrollcommand=scrolled, xscrollcommand=horizontal.set)
    text.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    return text


def preview_header(parent: tk.Frame) -> tk.Frame:
    header = tk.Frame(parent, bg=theme.BG_DARK)
    header.pack(fill="x", padx=6, pady=(8, 4))
    tk.Label(
        header,
        text=tr("common.output_preview", "  OUTPUT PREVIEW"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
    ).pack(side="left")
    return header


class EditablePreview:
    """The live output of a wizard in ``text``, which the user can edit.

    ``output`` gives all of it, and ``script`` only what the user can edit. ``take``
    gets that script before and after an edit, and puts the edit into the form. The
    last two raise ValueError for broken script, and a ``take`` that returns False has
    told the user itself why the edit stays open. The buttons are in ``header``.
    """

    def __init__(
        self,
        header: tk.Frame,
        text: tk.Text,
        *,
        output: Callable[[], str],
        script: Callable[[], str],
        take: Callable[[str, str], bool | None],
    ) -> None:
        self.text = text
        self._output = output
        self._script = script
        self._take = take
        self.editing = False
        self._shown = ""  # the script before the edit
        self.edit_button = button(header, "", self._edit_or_apply, side="right")
        self._discard_button = button(
            header, tr("focus_code.discard", "Discard"), self.stop_editing, side="right"
        )
        self._mode = tk.Label(
            header, bg=theme.BG_DARK, font=(theme.UI_FONT, 8, "italic")
        )
        self._mode.pack(side="right", padx=4)
        self._set_editing(False)

    def _set_editing(self, editing: bool) -> None:
        self.editing = editing
        if editing:
            self.edit_button.config(
                text=tr("focus_code.apply_changes", "Apply Changes"),
                bg=theme.GREEN_BG,
                fg=theme.GREEN_LIGHT,
            )
            self._discard_button.pack(side="right", padx=3, before=self._mode)
            self._mode.config(text=tr("common.editing", "editing..."), fg=theme.YELLOW)
            self.text.config(
                state="normal",
                undo=True,
                bg=theme.GREEN_BG_DIM,
                highlightbackground=theme.GREEN_LIGHT,
            )
        else:
            self.edit_button.config(
                text=tr("common.edit", "Edit"), bg=theme.BG_CARD, fg=theme.TEXT
            )
            self._discard_button.pack_forget()
            self._mode.config(text=tr("common.live", "live"), fg=theme.TEXT_DIM)
            self.text.config(
                state="disabled",
                undo=False,
                bg=theme.BG_DARK,
                highlightbackground=theme.BORDER_G,
            )

    def refresh(self, *_event: object) -> None:
        """Show the output for the form as it is now, unless it is being edited."""
        if self.editing:
            return
        try:
            output = self._output()
        except Exception as exc:  # Whatever is wrong, the form stays usable.
            _log.error("Preview build failed: %s", exc, exc_info=True)
            add_error(f"Preview build failed: {exc}\n{traceback.format_exc()}")
            return
        self.text.config(state="normal")
        self.text.replace("1.0", "end", output)  # keeps the scroll position
        self.text.config(state="disabled")

    def _edit_or_apply(self) -> None:
        if self.editing:
            self.apply()
            return
        try:
            self._shown = self._script()
        except ValueError as exc:
            self._report(exc)
            return
        self._set_editing(True)
        self.text.replace("1.0", "end", self._shown)
        self.text.edit_reset()
        self.text.focus_set()

    def edited(self) -> bool:
        """Whether there are edits that the form doesn't have yet."""
        return self.editing and self.text.get("1.0", "end-1c") != self._shown

    def apply(self) -> bool:
        """Put an edit into the form. False when it can't be read and is still open."""
        if self.edited():
            try:
                taken = self._take(self._shown, self.text.get("1.0", "end-1c"))
            except ValueError as exc:
                self._report(exc)
                taken = False
            if taken is False:
                return False
        if self.editing:
            self.stop_editing()
        return True

    def _report(self, exc: ValueError) -> None:
        title = tr("dialog.parse_error.title", "Parse Error")
        report_error(str(exc), parent=self.text, title=title)

    def stop_editing(self) -> None:
        """Leave an edit without taking it, and show the output of the form."""
        self._set_editing(False)
        self.refresh()

    def get(self) -> str:
        """The output with an edit put into the form, or "" when it can't be read."""
        return self._output() if self.apply() else ""
