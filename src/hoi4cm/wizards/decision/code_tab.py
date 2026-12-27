"""The Code tab of the Decision Maker: the generated files, and edits to them."""

import os
import re
import tkinter as tk
from functools import partial
from tkinter import messagebox
from typing import TYPE_CHECKING

from hoi4cm.core import convert_newlines, newline_style, read_existing_file, tr
from hoi4cm.mod import WorkspaceFiles
from hoi4cm.script import merge_defined_text
from hoi4cm.script.merge import merge_versions
from hoi4cm.ui import report_write_failure, theme
from hoi4cm.ui.widgets import Tooltip
from hoi4cm.wizards import _generators
from hoi4cm.wizards._layout import (
    EditablePreview,
    button,
    on_text_change,
    script_preview,
)
from hoi4cm.wizards.decision.edited_code import apply_decisions_code
from hoi4cm.wizards.decision.records import dedup_decision_state

if TYPE_CHECKING:
    from hoi4cm.wizards.decision.window import DecisionWizard

DECISIONS = "decisions .txt"
CATEGORIES = "categories .txt"
LOCALISATION = "localisation .yml"
SCRIPTED_LOC = "scripted_loc .txt"

# How many lines above and below the screen have their colors, too.
_MARGIN = 40
# Text tag, theme color and what it colors. Where two match, the later one wins.
_SYNTAX = (
    (
        "kw_block",
        "SYN_KEYWORD",
        re.compile(
            r"\b(allowed|visible|available|trigger|effect|"
            r"modifier|complete_effect|remove_effect|cancel_effect|"
            r"timeout_effect|ai_will_do|immediate|on_map_area|"
            r"activation|highlight_states|targets|war_with_on_timeout|"
            r"remove_trigger|cancel_trigger|target_trigger|"
            r"target_root_trigger|defined_text|text)\b"
        ),
    ),
    ("kw_value", "SYN_VALUE", re.compile(r"\byes\b|\bno\b")),
    ("kw_number", "SYN_NUMBER", re.compile(r"(?<![\w])(-?\d+\.?\d*)(?![\w])")),
    ("kw_comment", "SYN_COMMENT", re.compile(r"#[^\n]*")),
    ("kw_string", "SYN_STRING", re.compile(r'"[^"\n]*"')),
    ("kw_gfx", "SYN_GFX", re.compile(r"\bGFX_[\w]+")),
    (
        "kw_scope",
        "SYN_SCOPE",
        re.compile(
            r"\b(country_event|news_event|state_event|unit_leader_event|"
            r"character_event|ROOT|FROM|PREV|THIS|any_country|"
            r"every_country|random_country|owner|controller)\b"
        ),
    ),
)


class DecisionCodeTab:
    """The Code tab, and the files the window generates."""

    def __init__(self, wizard: DecisionWizard) -> None:
        self.wizard = wizard
        self.app = wizard.app
        self.win = wizard.win
        self._files = {
            DECISIONS: self.gen_decisions_file,
            CATEGORIES: self.gen_categories_file,
            LOCALISATION: self.gen_yml,
            SCRIPTED_LOC: self._gen_scripted_loc,
        }
        self._open = DECISIONS
        # The preview shows it while the tab is open.
        self.frame = tk.Frame(wizard.layout.preview, bg=theme.BG_DARK)
        self._file_buttons = self._build_file_row()
        row = tk.Frame(self.frame, bg=theme.BG_DARK)
        row.pack(fill="x", pady=3)
        edit_buttons = tk.Frame(row, bg=theme.BG_DARK)
        edit_buttons.pack(side="left", padx=3)
        copy = tr("common.copy_to_clipboard", "Copy to Clipboard")
        button(row, copy, self._copy, side="right")
        self._wrap_button = button(
            row, tr("common.wrap", "Wrap"), self._toggle_wrap, side="right"
        )
        self._size_label = tk.Label(
            row, bg=theme.BG_DARK, fg=theme.TEXT_DIM, font=(theme.UI_FONT, 8)
        )
        self._size_label.pack(side="right", padx=8)
        self._text = script_preview(self.frame, on_scroll=self._color_lines)
        self._text.config(fg=theme.TEXT_MUTED)
        for tag, color, _pattern in _SYNTAX:
            self._text.tag_config(tag, foreground=getattr(theme, color))
        on_text_change(self._text, self._text_changed)
        self._editor = EditablePreview(
            edit_buttons,
            self._text,
            output=self._code,
            script=self._code,
            take=self._take,
        )
        Tooltip(
            self._editor.edit_button,
            tr(
                "decision.code.edit_hint",
                "You can edit decisions .txt and scripted_loc .txt here.\n"
                "The other two follow the form.",
            ),
        )
        self._mark_open_file()

    def _build_file_row(self) -> dict[str, tk.Button]:
        row = tk.Frame(self.frame, bg=theme.BG_PANEL)
        row.pack(fill="x")
        buttons = {}
        for name in self._files:
            buttons[name] = tk.Button(
                row,
                text=name,
                command=partial(self._open_file, name),
                bg=theme.BG_PANEL,
                relief="flat",
                font=(theme.UI_FONT, 9),
                cursor="hand2",
                padx=12,
                pady=5,
            )
            buttons[name].pack(side="left")
        return buttons

    def refresh(self) -> None:
        """Generate the open file anew, and stay at the same line.

        An edit stays, too. Applying it keeps what has changed since it began.
        """
        self._editor.refresh()

    def apply(self) -> bool:
        """Put edited decisions into the records. False while the code has a mistake."""
        return self._open != DECISIONS or self._editor.apply()

    def leave(self) -> bool:
        """Finish an edit before its text goes away. False when the user stays at it."""
        if self._open == SCRIPTED_LOC and self._editor.edited():
            # Applying this one changes a file of the mod, so the user has to decide.
            apply = messagebox.askyesnocancel(
                SCRIPTED_LOC,
                tr(
                    "focus_code.apply_before_closing",
                    "Your changes to this code are not applied yet.\n\n"
                    "Apply them before closing?",
                ),
                parent=self.win,
            )
            if apply is None:
                return False
            if not apply:
                self._editor.stop_editing()
        return self._editor.apply()

    def _open_file(self, name: str) -> None:
        if self.leave():
            self._open = name
            self._mark_open_file()
            self.refresh()
            self._text.yview_moveto(0)

    def _mark_open_file(self) -> None:
        for name, file_button in self._file_buttons.items():
            file_button.config(fg=theme.TEXT if name == self._open else theme.TEXT_DIM)
        can_edit = self._open in (DECISIONS, SCRIPTED_LOC)
        self._editor.edit_button.config(state="normal" if can_edit else "disabled")

    def _code(self) -> str:
        """The open file for the records as they are now."""
        return self._files[self._open]()

    def _text_changed(self) -> None:
        text = self._text.get("1.0", "end-1c")
        size = tr(
            "decision.code.line_count",
            "{lines} lines · {chars} chars",
            lines=text.count("\n") + 1,
            chars=len(text),
        )
        # The buttons of an edit take its place.
        self._size_label.config(text="" if self._editor.editing else size)
        self._color_lines()

    def _color_lines(self) -> None:
        """Color the lines on the screen, and some around them for the next scroll.

        A big file has 40,000 lines, too many to color them all after each change.
        """
        text = self._text
        first = max(1, int(text.index("@0,0").partition(".")[0]) - _MARGIN)
        start = f"{first}.0"
        end = text.index(f"@0,{text.winfo_height()} + {_MARGIN} lines lineend")
        lines = text.get(start, end).split("\n")
        for tag, _color, pattern in _SYNTAX:
            text.tag_remove(tag, start, end)
            for number, line in enumerate(lines, first):
                for match in pattern.finditer(line):
                    text.tag_add(
                        tag, f"{number}.{match.start()}", f"{number}.{match.end()}"
                    )

    def _toggle_wrap(self) -> None:
        wrapped = self._text.cget("wrap") == "word"
        self._text.config(wrap="none" if wrapped else "word")
        self._wrap_button.config(
            text=tr("common.wrap", "Wrap") if wrapped else tr("common.unwrap", "Unwrap")
        )

    def _copy(self) -> None:
        self.win.clipboard_clear()
        self.win.clipboard_append(self._text.get("1.0", "end-1c"))
        self.wizard.show_status(tr("common.status.copied", "  ok  Copied"))

    def _take(self, shown: str, typed: str) -> bool:
        """Take an edit over, for the two files that can be read back."""
        if self._open == SCRIPTED_LOC:
            return self._save_scripted_loc(typed)
        self._take_decisions(shown, typed)
        return True

    def _take_decisions(self, shown: str, typed: str) -> None:
        """Put the edits that made ``typed`` out of ``shown`` into the records."""
        wizard = self.wizard
        now = self.gen_decisions_file()
        if now != shown:  # by the form or the record list, since the edit began
            typed = merge_versions(now, shown, typed) or typed
        cats, decs = apply_decisions_code(typed, wizard.cats, wizard.decs)
        wizard.snapshot()
        # The same category twice in the code is one category.
        wizard.set_records(*dedup_decision_state(cats, decs))
        wizard.refresh()
        wizard.autosave()
        wizard.show_status(
            tr(
                "decision.status.code_applied",
                "  ✓  Applied — {categories} categories, "
                "{decisions} decisions parsed from code",
                categories=len(wizard.cats),
                decisions=len(wizard.decs),
            )
        )

    def _save_scripted_loc(self, code: str) -> bool:
        """Merge the code into the scripted loc file of Edit Targets, or copy it.

        False when the file can't be written.
        """
        path = self.app.edit_scripted_loc_file
        if not path:
            self.win.clipboard_clear()
            self.win.clipboard_append(code)
            self.wizard.show_status(
                tr(
                    "decision.status.copied_no_scripted_loc",
                    "  ok  Copied (no scripted loc file set in Edit Targets)",
                )
            )
            return True
        try:
            existing, encoding = read_existing_file(
                path, "selected scripted loc file could not be read"
            )
            WorkspaceFiles().write_text(
                path,
                convert_newlines(
                    merge_defined_text(existing, code), newline_style(existing)
                ),
                encoding=encoding,
            )
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            report_write_failure(
                self.win,
                path,
                error,
                title=tr("dialog.save_error.title", "Save Error"),
            )
            return False
        self.wizard.show_status(
            tr(
                "decision.status.scripted_loc_saved",
                "  ✓  Scripted loc saved to {file}",
                file=os.path.basename(path),
            )
        )
        return True

    def _gen_scripted_loc(self) -> str:
        return _generators.generate_decision_scripted_loc(
            self.wizard.cats, self.wizard.decs
        )

    def gen_decisions_file(self) -> str:
        self.wizard.form.save()
        return _generators.generate_decisions_file(self.wizard.cats, self.wizard.decs)

    def gen_categories_file(self) -> str:
        self.wizard.form.save()
        return _generators.generate_decision_categories_file(
            self.wizard.cats, self.wizard.decs
        )

    def gen_script(self) -> str:
        """Both script files, for Generate. Empty while the code has a mistake."""
        if not self.apply():
            return ""
        return self.gen_categories_file() + "\n" + self.gen_decisions_file()

    def gen_yml(self) -> str:
        self.wizard.form.save()
        return _generators.generate_decision_loc_yml(
            self.wizard.cats,
            self.wizard.decs,
            loc_language=self.app.app_config.loc_language,
        )
