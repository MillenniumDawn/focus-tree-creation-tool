"""The Decision Maker window: records, undo, autosave and the record list."""

import copy
import tkinter as tk
import uuid
from collections.abc import Callable
from tkinter import messagebox
from typing import Any

from hoi4cm.core import autosave_path, tr
from hoi4cm.ui import theme
from hoi4cm.ui.block_list import Block, VirtualBlockList
from hoi4cm.ui.shortcuts import sequences
from hoi4cm.ui.widgets import Debouncer
from hoi4cm.wizards._layout import (
    WizardLayout,
    badge,
    bind_click,
    button,
    record_list_head,
)
from hoi4cm.wizards._session import Autosave, read_session
from hoi4cm.wizards.decision.code_tab import DecisionCodeTab
from hoi4cm.wizards.decision.files import DecisionFileActions
from hoi4cm.wizards.decision.form import DecisionForm
from hoi4cm.wizards.decision.history import DecisionHistory, State
from hoi4cm.wizards.decision.images import ImageLabel
from hoi4cm.wizards.decision.loc_text import strip_loc_codes
from hoi4cm.wizards.decision.preview import DecisionPreview
from hoi4cm.wizards.decision.records import (
    DecisionFiles,
    Records,
    Selection,
    decision_has_tags,
    decision_pp_cost,
    filter_record_list,
    listed_rows,
    new_category_record,
    new_decision_record,
    restore_decision_autosave,
    restore_decision_state,
    row_after_delete,
)


class RecordRows:
    """The record list rows that exist now, by record uid.

    The list builds and destroys rows as it scrolls, so each row leaves this
    registry when its widget is destroyed.
    """

    def __init__(self) -> None:
        # The bar at the left, its color while the row is selected, and the rest.
        self.live: dict[str, tuple[tk.Frame, str, tk.Frame]] = {}

    def add(self, uid: str, bar: tk.Frame, bar_color: str, body: tk.Frame) -> None:
        row = (bar, bar_color, body)
        self.live[uid] = row

        def forget(_event) -> None:
            # A newer row may already stand for the same record.
            if self.live.get(uid) is row:
                del self.live[uid]

        body.bind("<Destroy>", forget)

    def highlight(self, selected_uid: object) -> None:
        """Recolor the rows without rebuilding them."""
        for uid, (bar, bar_color, body) in self.live.items():
            selected = uid == selected_uid
            old, new = body["bg"], theme.FC_SEL if selected else theme.BG_PANEL
            if old != new:
                _recolor(body, old, new)
                bar.config(bg=bar_color if selected else new)


def _recolor(widget: tk.Misc, old: str, new: str) -> None:
    """Change the background of a widget and all in it, apart from badges."""
    if widget["bg"] == old:
        widget["bg"] = new
    for child in widget.winfo_children():
        _recolor(child, old, new)


_WINDOW_NAME = "decision_maker"
_TEXT_EDITING_WIDGET_CLASSES = frozenset(
    {"Entry", "Text", "Spinbox", "TEntry", "TCombobox", "TSpinbox"}
)


def record_shortcut_applies(widget_class: str) -> bool:
    """Return False when the key belongs to native text editing."""
    return widget_class not in _TEXT_EDITING_WIDGET_CLASSES


def _record_key_handler(action: Callable[[], None]) -> Callable[[tk.Event], None]:
    """Wrap a record shortcut so it yields to a focused text field."""

    def handler(event: tk.Event) -> None:
        widget = event.widget
        widget_class = widget.winfo_class() if isinstance(widget, tk.Misc) else ""
        if record_shortcut_applies(widget_class):
            action()

    return handler


class DecisionWizard:
    """Own the records and the window, and connect its parts.

    ``form``, ``preview``, ``code`` and ``file_actions`` each build one part of the
    window. They read and change the records through this class.

    A change other than an edit in the form starts with ``snapshot``, which also saves
    the form, and ends with ``refresh``, which shows the records anew. The form calls
    ``before_edit``. Both of them add a step for Undo.
    """

    def __init__(self, app: Any) -> None:
        self.app = app
        self.win = tk.Toplevel(app, name=_WINDOW_NAME)
        self.win.title(tr("wizard.decision.title", "Decision Maker"))
        self.layout = WizardLayout(
            self.win,
            tr("wizard.decision.header", "DECISION MAKER"),
            properties=tr("decision.properties_header", "  DECISION PROPERTIES"),
        )

        self.autosave_path = autosave_path("decision.json")
        self.history = DecisionHistory()
        self.cats: list[dict[str, Any]] = []
        self.decs: list[dict[str, Any]] = []
        self.selected: Selection = (None, None)
        self.files = DecisionFiles()
        self.cat_expanded: dict[str, bool] = {}
        # Categories hidden from the preview hold False.
        self.cat_visible: dict[str, bool] = {}
        self.tree_rows = RecordRows()
        # Lets the record list and the open tab follow an edit in the form.
        self.show_edits = Debouncer(self.win, 80, self._show_records)

        self.form = DecisionForm(self)
        self.code = DecisionCodeTab(self)
        self.preview = DecisionPreview(self)
        self.file_actions = DecisionFileActions(self)

        self._build_header()
        self._build_record_list()
        self.file_actions.build_buttons()
        self._autosave = Autosave(self.win, self.autosave_path, self._session)
        self.layout.actions(
            save=self.file_actions.save_to_mod,
            save_hint=tr("common.save_to_mod", "Save to Mod"),
            generate=self.code.gen_script,
            close=self._close,
            may_stay=True,
        )
        self.refresh()
        # Read now, because an import here soon replaces the file with its own autosave.
        saved = self._read_autosave()
        if saved is not None:
            self.win.after(50, self._offer_autosave, saved)

    # Records

    def get_record(self, kind: str | None, uid: str | None) -> dict[str, Any] | None:
        """The category (``"cat"``) or decision (``"dec"``) with this uid."""
        records = {"cat": self.cats, "dec": self.decs}.get(kind or "", [])
        return next((record for record in records if record["uid"] == uid), None)

    def set_records(
        self, cats: list[dict[str, Any]], decs: list[dict[str, Any]]
    ) -> None:
        self.cats[:] = cats
        self.decs[:] = decs

    def decs_for(self, cat_uid: str) -> list[dict[str, Any]]:
        return [dec for dec in self.decs if dec["cat_uid"] == cat_uid]

    def open_record(self, kind: str, uid: str) -> None:
        """Show a record in the form, after a click on it in the list or the preview."""
        if self.selected != (kind, uid):
            self.form.save()
            self.selected = kind, uid
            self.tree_rows.highlight(uid)
            self.form.show_selected()
        self._scroll_to_selected()

    def open_new(self, kind: str | None, uid: str) -> None:
        """Show a record that was just added. A search that would hide it ends."""
        self.selected = kind, uid
        if self.selected not in self._listed_rows():
            self._tree_filter.set("")
        self.refresh()

    def _scroll_to_selected(self) -> None:
        self._show_in_list()
        self.preview.see(self.selected[1])

    def _selected_category(self) -> dict[str, Any] | None:
        """The selected category, or the one that holds the selected decision."""
        record = self.get_record(*self.selected)
        if record is not None and self.selected[0] == "dec":
            return self.get_record("cat", record["cat_uid"])
        return record

    def refresh(self) -> None:
        """Show the records everywhere after a change outside the form."""
        self.form.show_selected()
        self._show_records()
        self._scroll_to_selected()

    def _show_records(self) -> None:
        self.rebuild_tree()
        self.preview.rebuild()

    def show_status(self, text: str) -> None:
        self.layout.status.config(text=text)

    # Undo and autosave

    def snapshot(self) -> None:
        """Save the form, then add a step that leads back to how everything is now."""
        self.form.save()
        self.history.add(self._state())

    def before_edit(self, keys: tuple[str, ...]) -> None:
        """Add a step before the form changes these fields of the selected record."""
        self.history.add(self._state(keys))

    def _state(self, keys: tuple[str, ...] = ()) -> State:
        return State(self.cats, self.decs, self.files.copy(), self.selected, keys)

    def _undo(self, *, edits_only: bool = False) -> None:
        self.form.save()
        if self._go_to(self.history.undo(self._state(), edits_only=edits_only)):
            self.show_status(tr("common.status.undo_applied", "  undo applied"))
        elif not edits_only:
            self.show_status(
                tr("common.status.nothing_to_undo", "  !  Nothing to undo")
            )

    def _redo(self, *, edits_only: bool = False) -> None:
        self.form.save()
        if self._go_to(self.history.redo(self._state(), edits_only=edits_only)):
            self.show_status(tr("common.status.redo_applied", "  redo applied"))
        elif not edits_only:
            self.show_status(
                tr("common.status.nothing_to_redo", "  !  Nothing to redo")
            )

    def undo_edit(self) -> None:
        """Take back the last step if it was an edit in the form, not an import."""
        self._undo(edits_only=True)

    def redo_edit(self) -> None:
        self._redo(edits_only=True)

    def _go_to(self, state: State | None) -> bool:
        """Show a state, and the field that an edit had changed. False without one."""
        if state is None:
            return False
        state.files.keep_saved(self.files)
        self.files, self.selected = state.files, state.selected
        restore_decision_state(self.cats, self.decs, (state.cats, state.decs))
        self.refresh()
        self.form.show_field(state.fields)
        return True

    def _close(self) -> None:
        if self.code.leave():
            self._autosave.close()

    def autosave(self) -> None:
        """Save the session now, not only in the next minute."""
        self._autosave.save()

    def _session(self) -> dict[str, Any]:
        """What the autosave keeps."""
        self.form.save()
        uids = [record["uid"] for record in (*self.cats, *self.decs)]
        files = self.files.to_autosave(uids)
        return {"cats": self.cats, "decs": self.decs, "files": files}

    def _read_autosave(self) -> tuple[Records, Records, DecisionFiles] | None:
        """The records of the last session and their files, if it left any."""
        data = read_session(self.autosave_path)
        records = restore_decision_autosave(data)
        if records is None:
            return None
        cats, decs = records
        files = DecisionFiles.from_autosave(data.get("files"), [*cats, *decs])
        return cats, decs, files

    def _offer_autosave(self, saved: tuple[Records, Records, DecisionFiles]) -> None:
        cats, decs, files = saved
        if messagebox.askyesno(
            tr("decision.dialog.restore_autosave.title", "Restore autosave"),
            tr(
                "decision.dialog.restore_autosave.body",
                "An autosave was found with {categories} categories "
                "and {decisions} decisions.\nRestore it?",
                categories=len(cats),
                decisions=len(decs),
            ),
            parent=self.win,
        ):
            restore_decision_state(self.cats, self.decs, (cats, decs))
            self.files = files
            self.selected = "cat", cats[0]["uid"]
            self.refresh()

    # Header and record list

    def _build_header(self) -> None:
        header = self.layout.header
        button(
            header,
            tr("decision.new_category", "+ New Category"),
            self._add_cat,
            theme.GREEN,
        )
        button(
            header,
            tr("decision.new_decision", "+ New Decision"),
            self._add_dec,
            theme.BLUE,
        )
        button(header, tr("common.undo", "Undo"), self._undo)
        button(header, tr("common.redo", "Redo"), self._redo)
        for key in ("Ctrl+Y", "Ctrl+Shift+Z"):
            # A focused form field listens for Tk's virtual event. Some platforms
            # only associate one of these shortcuts with it by default.
            self.win.event_add("<<Redo>>", *sequences(key))
            for sequence in sequences(key):
                self.win.bind(sequence, _record_key_handler(self._redo))
        # Bound on the window, not app-wide, so the keys stay inside this wizard and
        # go away with it. Text fields keep their native Delete, Undo and Ctrl+D.
        for key, action in (
            ("<Control-z>", self._undo),
            ("<Control-Z>", self._undo),
            ("<Delete>", self.delete_selected),
            ("<Control-d>", self.duplicate_selected),
            ("<Control-D>", self.duplicate_selected),
        ):
            self.win.bind(key, _record_key_handler(action))

    def _build_record_list(self) -> None:
        parent = self.layout.records
        self._tree_filter = record_list_head(
            parent,
            tr("decision.tree_header", "  CATEGORIES & DECISIONS"),
            self._show_matches,
        )
        self._build_visibility_buttons(parent)
        tk.Frame(parent, bg=theme.BORDER_G, height=1).pack(fill="x")
        self.tree_status = tk.Label(
            parent,
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
            pady=3,
        )
        self.tree_status.pack(side="bottom", fill="x")
        self.tree_list = VirtualBlockList(parent, background=theme.BG_PANEL)
        self.tree_list.pack(fill="both", expand=True)

    def _build_visibility_buttons(self, parent: tk.Frame) -> None:
        """The buttons that choose which categories the preview shows."""
        row = tk.Frame(parent, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=4, pady=2)
        tk.Label(
            row,
            text=tr("common.preview", "Preview:"),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
        ).pack(side="left", padx=(2, 4))
        for label, command, color in (
            (
                tr("decision.show_all", "Show All"),
                lambda: self._show_in_preview(lambda _cat: True),
                theme.TEAL,
            ),
            (
                tr("decision.hide_all", "Hide All"),
                lambda: self._show_in_preview(lambda _cat: False),
                theme.TEXT_DIM,
            ),
            (tr("decision.solo", "Solo"), self._show_only_selected, theme.GOLD),
        ):
            tk.Button(
                row,
                text=label,
                command=command,
                bg=theme.BG_CARD,
                fg=color,
                relief="flat",
                font=(theme.UI_FONT, 8),
                cursor="hand2",
                padx=6,
                pady=2,
            ).pack(side="left", padx=1)

    def _show_in_preview(self, shown: Callable[[dict[str, Any]], bool]) -> None:
        for cat in self.cats:
            self.cat_visible[cat["uid"]] = shown(cat)
        self._show_records()

    def _show_only_selected(self) -> None:
        selected = self._selected_category()
        if selected is not None:
            self._show_in_preview(lambda cat: cat is selected)

    def _toggle_in_preview(self, uid: str) -> None:
        self.cat_visible[uid] = not self.cat_visible.get(uid, True)
        self._show_records()

    def _query(self) -> str:
        """What the user searches the list for, empty when they don't."""
        return self._tree_filter.get().strip()

    def _listed_rows(self) -> list[Selection]:
        """Every row of the list from the top, with those in closed categories."""
        return listed_rows(self.cats, self.decs_for, self._query())

    def _show_matches(self) -> None:
        """List what matches the search. Its end leads back to the selected record."""
        self.rebuild_tree()
        if self._query():
            self.tree_list.canvas.yview_moveto(0)
        else:
            self._show_in_list()

    def _show_in_list(self) -> None:
        """Scroll to the selected record, and open the category it is in."""
        kind, uid = self.selected
        record = self.get_record(kind, uid)
        if record and kind == "dec" and not self._is_open(record["cat_uid"]):
            self._toggle_category(record["cat_uid"])
        self.tree_list.see(uid)

    def _is_open(self, cat_uid: str) -> bool:
        """Whether the list shows the decisions of a category. A search always does."""
        return bool(self._query()) or self.cat_expanded.get(cat_uid, True)

    def _toggle_category(self, uid: str) -> None:
        """Open or close a category in the list, except during a search."""
        if not self._query():
            self.cat_expanded[uid] = not self._is_open(uid)
            self.rebuild_tree()

    def rebuild_tree(self) -> None:
        blocks: list[Block] = []
        for cat, decs in filter_record_list(self.cats, self.decs_for, self._query()):
            expanded = self._is_open(cat["uid"])
            blocks.append(self._category_block(cat, len(decs), expanded))
            if expanded:
                blocks.extend(map(self._decision_block, decs))
        self.tree_list.set_blocks(blocks)
        self.tree_status.config(
            text=tr(
                "decision.status.tree_counts",
                "  {decisions} decisions  ·  {categories} categories",
                decisions=sum(len(self.decs_for(cat["uid"])) for cat in self.cats),
                categories=len(self.cats),
            )
        )

    def _category_block(self, cat: dict[str, Any], count: int, expanded: bool) -> Block:
        return Block(
            lambda parent: self._category_row(parent, cat, count, expanded),
            "category",
            key=cat["uid"],
        )

    def _decision_block(self, dec: dict[str, Any]) -> Block:
        return Block(
            lambda parent: self._decision_row(parent, dec),
            ("decision", decision_has_tags(dec)),
            key=dec["uid"],
        )

    def _start_row(
        self, parent: tk.Misc, uid: str, bar_color: str
    ) -> tuple[tk.Frame, tk.Frame, tk.Frame]:
        """A row's outer frame, the part to click and the part to fill."""
        selected = uid == self.selected[1]
        bg = theme.FC_SEL if selected else theme.BG_PANEL
        outer = tk.Frame(parent, bg=theme.BG_PANEL)
        row = tk.Frame(outer, bg=theme.BG_PANEL, cursor="hand2")
        row.pack(fill="x")
        bar = tk.Frame(row, bg=bar_color if selected else theme.BG_PANEL, width=2)
        bar.pack(side="left", fill="y")
        body = tk.Frame(row, bg=bg)
        body.pack(fill="x", expand=True)
        tk.Frame(outer, bg=theme.BORDER, height=1).pack(fill="x")
        self.tree_rows.add(uid, bar, bar_color, body)
        return outer, row, body

    def _row_icon(
        self, body: tk.Frame, key: str, size: int, otherwise: str
    ) -> tk.Label:
        """The record's icon, or an emoji when it has none or the mod lacks it."""
        image = self.preview.images.icon(key.strip(), size)
        if image is None:
            return tk.Label(
                body, text=otherwise, bg=body["bg"], font=(theme.UI_FONT, size // 2)
            )
        return ImageLabel(body, image, bg=body["bg"])

    def _category_row(
        self, parent: tk.Misc, cat: dict[str, Any], count: int, expanded: bool
    ) -> tk.Frame:
        uid = cat["uid"]
        visible = self.cat_visible.get(uid, True)
        outer, row, body = self._start_row(parent, uid, theme.GOLD)
        bg = body["bg"]
        arrow = tk.Label(
            body,
            text="▼" if expanded else "▶",
            bg=bg,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            width=2,
        )
        arrow.pack(side="left", padx=(6, 2), pady=6)
        self._row_icon(body, cat.get("icon", ""), 24, "📁").pack(
            side="left", padx=(0, 2)
        )
        names = tk.Frame(body, bg=bg)
        names.pack(side="left", fill="x", expand=True, padx=6, pady=4)
        tk.Label(
            names,
            text=("" if visible else "🚫 ")
            + strip_loc_codes(cat["loc_name"] or cat["cat_id"]),
            bg=bg,
            fg=theme.GOLD if visible else theme.TEXT_DIM,
            font=(theme.UI_FONT, 10),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            names,
            text=cat["cat_id"],
            bg=bg,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
        ).pack(fill="x")
        tk.Button(
            body,
            text="👁" if visible else "🚫",
            command=lambda: self._toggle_in_preview(uid),
            bg=bg,
            fg=theme.TEAL if visible else theme.RED,
            relief="flat",
            font=(theme.UI_FONT, 10),
            cursor="hand2",
            padx=4,
            pady=0,
            highlightthickness=0,
            bd=0,
        ).pack(side="right", padx=(0, 2), pady=4)
        tk.Label(
            body,
            text=str(count),
            bg=theme.YELLOW_BG if visible else theme.BG_CARD,
            fg=theme.GOLD if visible else theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            padx=5,
            pady=1,
            highlightthickness=1,
            highlightbackground=theme.YELLOW_BD if visible else theme.BORDER_G,
        ).pack(side="right", padx=2, pady=6)

        def open_category(_event: tk.Event) -> None:
            # Another click on the selected category closes it.
            if self.selected == ("cat", uid) or not expanded:
                self._toggle_category(uid)
            self.open_record("cat", uid)

        bind_click(row, open_category)
        arrow.bind("<Button-1>", lambda _event: self._toggle_category(uid))
        return outer

    def _decision_row(self, parent: tk.Misc, dec: dict[str, Any]) -> tk.Frame:
        outer, row, body = self._start_row(parent, dec["uid"], theme.BLUE)
        bg = body["bg"]
        # Keeps rows one height whether or not the icon is found.
        tk.Frame(body, bg=bg, width=1, height=22).pack(side="left", pady=5)
        self._row_icon(body, dec.get("icon", ""), 20, "📋").pack(
            side="left", padx=(28, 3), pady=5
        )
        info = tk.Frame(body, bg=bg)
        info.pack(side="left", fill="x", expand=True, pady=4)
        tk.Label(
            info,
            text=strip_loc_codes(dec["loc_name"] or dec["dec_id"]),
            bg=bg,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 10),
            anchor="w",
        ).pack(fill="x")
        tags = tk.Frame(info, bg=bg)
        tags.pack(fill="x")
        if dec["targeted"] != "none":
            badge(tags, "T", theme.TEAL, theme.CYAN_BG, theme.CYAN_BD)
        cost = decision_pp_cost(dec)
        if cost:
            badge(tags, f"{cost}PP", theme.GOLD, theme.YELLOW_BG, theme.YELLOW_BD)
        if dec["chain"]:
            chain = dec["chain"][:8]
            badge(tags, chain, theme.PURPLE, theme.PURPLE_BG, theme.PURPLE_BD)
        bind_click(row, lambda _event: self.open_record("dec", dec["uid"]))
        return outer

    # Adding, deleting and duplicating

    def _add_cat(self) -> None:
        self.snapshot()
        cat = new_category_record()
        self.cats.append(cat)
        self.open_new("cat", cat["uid"])

    def _add_dec(self) -> None:
        cat = self._selected_category() or next(iter(self.cats), None)
        if cat is None:
            messagebox.showwarning(
                tr("decision.dialog.no_category.title", "No Category"),
                tr("decision.dialog.no_category.body", "Add a category first."),
                parent=self.win,
            )
            return
        self.snapshot()
        dec = new_decision_record(cat["uid"])
        self.decs.append(dec)
        self.open_new("dec", dec["uid"])

    def delete_selected(self) -> None:
        record = self.get_record(*self.selected)
        if record is None:
            return
        if self.selected[0] == "cat":
            self._delete_cat(record)
        else:
            self._delete_dec(record)

    def _delete_cat(self, cat: dict[str, Any]) -> None:
        """Delete a category and all its decisions, once the user agrees."""
        count = len(self.decs_for(cat["uid"]))
        if count:
            question = tr(
                "decision.dialog.delete_category.with_decisions",
                "Delete category '{name}' and its {count} decision(s)?",
                name=cat["cat_id"],
                count=count,
            )
        else:
            question = tr(
                "decision.dialog.delete_category.empty",
                "Delete category '{name}'?",
                name=cat["cat_id"],
            )
        title = tr("decision.dialog.delete_category.title", "Delete Category")
        if not messagebox.askyesno(title, question, parent=self.win):
            return
        self._delete(
            [c for c in self.cats if c is not cat],
            [d for d in self.decs if d["cat_uid"] != cat["uid"]],
        )

    def _delete_dec(self, dec: dict[str, Any]) -> None:
        if not messagebox.askyesno(
            tr("decision.dialog.delete_decision.title", "Delete Decision"),
            tr(
                "decision.dialog.delete_decision.body",
                "Delete decision '{name}'?",
                name=dec["dec_id"],
            ),
            parent=self.win,
        ):
            return
        self._delete(self.cats, [d for d in self.decs if d is not dec])

    def _delete(self, cats: Records, decs: Records) -> None:
        """Keep only these records, and go on to the row that is next in the list."""
        self.snapshot()
        rows = self._listed_rows()
        self.set_records(cats, decs)
        self.selected = row_after_delete(rows, self._listed_rows(), self.selected)
        self.refresh()

    def duplicate_selected(self) -> None:
        """Copy the selected decision, or the category with all its decisions."""
        record = self.get_record(*self.selected)
        if record is None:
            return
        self.snapshot()
        if self.selected[0] == "cat":
            new = self._add_copy(self.cats, record, "cat_id")
            for dec in self.decs_for(record["uid"]):
                self._add_copy(self.decs, dec, "dec_id")["cat_uid"] = new["uid"]
        else:
            new = self._add_copy(self.decs, record, "dec_id")
        self.open_new(self.selected[0], new["uid"])

    @staticmethod
    def _add_copy(
        records: list[dict[str, Any]], record: dict[str, Any], id_key: str
    ) -> dict[str, Any]:
        new = copy.deepcopy(record)
        new["uid"] = str(uuid.uuid4())
        new[id_key] += "_copy"
        records.append(new)
        return new


def open_decision_wizard(app: Any) -> None:
    """Open the Decision Maker, or show the open one: two would share one autosave."""
    win = app.children.get(_WINDOW_NAME)
    if win is None:
        DecisionWizard(app)
        return
    win.deiconify()
    win.lift()
    win.focus_set()
