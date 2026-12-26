"""The Code tab of the Decision Maker: the generated files, and edits to them."""

import os
import re
import tkinter as tk
from bisect import bisect_right
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from hoi4cm.core import convert_newlines, newline_style, read_existing_file, tr
from hoi4cm.mod import WorkspaceFiles
from hoi4cm.script import merge_defined_text
from hoi4cm.ui import report_error, report_write_failure, theme
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.widgets import Debouncer, Tooltip
from hoi4cm.wizards import _generators
from hoi4cm.wizards.decision.records import (
    apply_decisions_code,
    dedup_decision_state,
)

if TYPE_CHECKING:
    from hoi4cm.wizards.decision.window import DecisionWizard

DECISIONS = "decisions .txt"
CATEGORIES = "categories .txt"
LOCALISATION = "localisation .yml"
SCRIPTED_LOC = "scripted_loc .txt"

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
        # Made by ``build``, each time the tab opens.
        self.text: tk.Text
        self._file_buttons: dict[str, tk.Button]
        self._wrap_button: tk.Button
        self._size_label: tk.Label

    def build(self, body: tk.Frame) -> None:
        """Add the tab's widgets to ``body``."""
        self._build_file_row(body)
        self._build_buttons(body)
        self._build_text(body)
        self._mark_open_file()

    def refresh(self) -> None:
        """Generate the open file anew, and stay at the same line."""
        top = self.text.yview()[0]
        self._show_file()
        self.text.yview_moveto(top)

    def _build_file_row(self, body: tk.Frame) -> None:
        row = tk.Frame(body, bg=theme.BG_PANEL)
        row.pack(fill="x")
        self._file_buttons = {}
        for name in self._files:
            button = tk.Button(
                row,
                text=name,
                command=partial(self._open_file, name),
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                relief="flat",
                font=(theme.UI_FONT, 9),
                cursor="hand2",
                padx=12,
                pady=5,
            )
            button.pack(side="left")
            self._file_buttons[name] = button

    def _build_buttons(self, body: tk.Frame) -> None:
        row = tk.Frame(body, bg=theme.BG_DARK)
        row.pack(fill="x")
        apply_button = tk.Button(
            row,
            text=tr("decision.code.apply_edits", "Apply edits"),
            command=self._apply_edits,
            bg=theme.BG_CARD,
            fg=theme.GREEN,
            relief="flat",
            font=(theme.UI_FONT, 9, "bold"),
            cursor="hand2",
            padx=10,
            pady=3,
            highlightthickness=1,
            highlightbackground=theme.GREEN,
        )
        apply_button.pack(side="left", padx=6, pady=3)
        Tooltip(
            apply_button,
            tr(
                "decision.code.edit_hint",
                "Edit code directly then click Apply to save changes",
            ),
        )
        copy = tr("common.copy_to_clipboard", "Copy to Clipboard")
        self._plain_button(row, copy, self._copy).pack(side="right", padx=6, pady=3)
        self._wrap_button = self._plain_button(
            row, tr("common.wrap", "Wrap"), self._toggle_wrap
        )
        self._wrap_button.pack(side="right", padx=2, pady=3)
        self._size_label = tk.Label(
            row,
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="e",
        )
        self._size_label.pack(side="right", padx=8)

    @staticmethod
    def _plain_button(
        row: tk.Frame, text: str, command: Callable[[], None]
    ) -> tk.Button:
        return tk.Button(
            row,
            text=text,
            command=command,
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            relief="flat",
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            padx=10,
            pady=3,
        )

    def _build_text(self, body: tk.Frame) -> None:
        text = self.text = tk.Text(
            body,
            bg=theme.BG_DEEP,
            fg=theme.TEXT_MUTED,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            wrap="none",
            undo=True,
            highlightthickness=0,
        )
        vertical = ThemedScrollbar(body, command=text.yview)
        horizontal = ThemedScrollbar(body, orient="horizontal", command=text.xview)
        text.config(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        text.pack(fill="both", expand=True)
        for tag, color, _pattern in _SYNTAX:
            text.tag_config(tag, foreground=getattr(theme, color))
        highlight_later = Debouncer(text, 400, self._highlight)
        text.bind("<KeyRelease>", highlight_later)
        text.bind("<KeyRelease>", lambda _event: self._show_size(), add="+")

    def _open_file(self, name: str) -> None:
        self._open = name
        self._mark_open_file()
        self._show_file()

    def _mark_open_file(self) -> None:
        for name, button in self._file_buttons.items():
            button.config(fg=theme.TEXT if name == self._open else theme.TEXT_DIM)

    def _show_file(self) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", self._files[self._open]())
        self.text.edit_reset()  # so that an undo doesn't bring older code back
        self._highlight()
        self._show_size()

    def _highlight(self) -> None:
        text = self.text.get("1.0", "end")
        line_starts = [0, *(match.end() for match in re.finditer("\n", text))]

        def index(offset: int) -> str:
            # Tk counts from the start for "1.0 + n chars", too slow for a long file.
            line = bisect_right(line_starts, offset)
            return f"{line}.{offset - line_starts[line - 1]}"

        for tag, _color, pattern in _SYNTAX:
            self.text.tag_remove(tag, "1.0", "end")
            ends = [
                index(end) for match in pattern.finditer(text) for end in match.span()
            ]
            if ends:
                self.text.tag_add(tag, *ends)

    def _show_size(self) -> None:
        text = self.text.get("1.0", "end-1c")
        self._size_label.config(
            text=tr(
                "decision.code.line_count",
                "{lines} lines · {chars} chars",
                lines=text.count("\n") + 1,
                chars=len(text),
            )
        )

    def _toggle_wrap(self) -> None:
        wrapped = self.text.cget("wrap") == "word"
        self.text.config(wrap="none" if wrapped else "word")
        self._wrap_button.config(
            text=tr("common.wrap", "Wrap") if wrapped else tr("common.unwrap", "Unwrap")
        )

    def _copy(self) -> None:
        self.win.clipboard_clear()
        self.win.clipboard_append(self.text.get("1.0", "end-1c"))
        self.wizard.show_status(tr("common.status.copied", "  ok  Copied"))

    def _apply_edits(self) -> None:
        """Take the edited code over, for the two files that can be read back."""
        code = self.text.get("1.0", "end-1c").strip()
        if not code:
            self.wizard.show_status(
                tr("decision.status.nothing_to_apply", "  x  Nothing to apply")
            )
        elif self._open == DECISIONS:
            self._apply_decisions(code)
        elif self._open == SCRIPTED_LOC:
            self._save_scripted_loc(code)
        else:
            self.wizard.show_status(
                tr(
                    "decision.status.only_code_tabs_apply",
                    "  !  Only 'decisions .txt' and 'scripted_loc .txt' edits can"
                    " be applied",
                )
            )

    def _apply_decisions(self, code: str) -> None:
        wizard = self.wizard
        try:
            cats, decs = apply_decisions_code(code, wizard.cats, wizard.decs)
        except Exception as error:
            report_error(
                tr("decision.error.parse", "Parse error: {error}", error=error),
                error,
                parent=self.win,
                title=tr("dialog.parse_error.title", "Parse Error"),
            )
            return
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

    def _save_scripted_loc(self, code: str) -> None:
        """Merge the code into the scripted loc file of Edit Targets, or copy it."""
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
            return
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
            return
        self.wizard.show_status(
            tr(
                "decision.status.scripted_loc_saved",
                "  ✓  Scripted loc saved to {file}",
                file=os.path.basename(path),
            )
        )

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
        """Both script files, for the Generate button."""
        return self.gen_categories_file() + "\n" + self.gen_decisions_file()

    def gen_yml(self) -> str:
        self.wizard.form.save()
        return _generators.generate_decision_loc_yml(
            self.wizard.cats,
            self.wizard.decs,
            loc_language=self.app.app_config.loc_language,
        )
