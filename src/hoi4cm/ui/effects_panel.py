"""Effects panel: the sidebar Effects tab, the effect browser popup and the
per-effect parameter form.

Extracted from the monolith as a mixin so the methods keep operating on ``App``
state via ``self``. Behaviour is identical. Note: ``_apply_md_visibility`` (in
the monolith) mutates ``EFFECT_CATS`` in place, so the browser here — which
imports the same shared list — always sees the current Millennium Dawn set.
"""

import json
import tkinter as tk
from typing import TYPE_CHECKING, cast

from hoi4cm.core import EFFECT_CATS, EFFECT_DEFS, tr
from hoi4cm.core.app_config import AppConfig
from hoi4cm.core.undo import UndoStack
from hoi4cm.mod.index import ModIndex
from hoi4cm.models import Focus, FocusDocument
from hoi4cm.ui import theme
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.widgets import grab_when_visible


def _augment_character_suggestions(suggestions, fname, *, loaded, character_ids):
    if not loaded or fname not in ("character", "advisor"):
        return suggestions
    return sorted(set(suggestions).union(character_ids))


def _augment_scripted_suggestions(
    suggestions,
    fname,
    *,
    loaded,
    scripted_effect_ids,
    scripted_trigger_ids,
    on_action_ids,
):
    if not loaded:
        return suggestions
    if fname in ("effect", "scripted_effect", "effect_name"):
        return sorted(set(suggestions).union(scripted_effect_ids))
    if fname in ("limit", "trigger", "scripted_trigger", "trigger_name"):
        return sorted(set(suggestions).union(scripted_trigger_ids))
    if fname in ("on_action", "on_actions"):
        return sorted(set(suggestions).union(on_action_ids))
    return suggestions


def _effects_signature(focus, effects):
    """Value signature of a focus's effects for the refresh-skip.

    Covers the focus id plus every type and field pair the cards render, so
    two signatures can only match when a rebuild would draw the same thing.
    Object ids are deliberately not part of it: CPython reuses addresses, so
    a freed focus's id comes back on an unrelated one and skips a rebuild
    that was needed. Values go in as `repr` so the signature holds no
    reference to the live dicts an in-place edit would mutate under it.
    """
    return (
        getattr(focus, "id", None),
        tuple(
            (
                eff.get("type"),
                tuple(sorted((k, repr(v)) for k, v in eff.get("fields", {}).items())),
            )
            for eff in effects
        ),
    )


def _next_unused_raw_key(fields):
    """First ``keyN`` name not already present in ``fields``."""
    n = 0
    while f"key{n}" in fields:
        n += 1
    return f"key{n}"


def _rename_key_in_place(fields, old, new) -> None:
    """Rename ``old`` to ``new`` in ``fields``, keeping the key's slot order."""
    renamed = {new if name == old else name: entry for name, entry in fields.items()}
    fields.clear()
    fields.update(renamed)


def _key_rename_pending(fields, key, new) -> bool:
    """Whether typing ``new`` for the ``key`` row stays pending: taken, empty,
    internal, or a rename to ``raw`` while sibling user fields exist."""
    if new == key:
        return False
    if new in fields or not new.strip() or new.startswith("_"):
        return True
    if new == "raw" and any(
        name != key and not str(name).startswith("_") for name in fields
    ):
        return True
    return False


class _RawFieldRow:
    """Row-key state shared by one raw effect's key and value entry bindings."""

    def __init__(self, panel, idx, key):
        self._panel = panel
        self._idx = idx
        self.key = key
        self._pending = False
        self._entry: tk.Entry | None = None
        # 4-tuple: cannot collide with _write_effect_field's fname tokens.
        self._run = ("key", getattr(panel.selected, "id", None), idx, key)

    def attach(self, entry) -> None:
        """Bind the key entry so pending text can be flagged on the widget."""
        self._entry = entry
        self._style_pending(self._pending)

    def _set_pending(self, pending: bool) -> None:
        """Flag unusable text on the key entry until the name resolves."""
        if pending == self._pending:
            return
        self._pending = pending
        self._style_pending(pending)

    def _style_pending(self, pending: bool) -> None:
        if self._entry is None:
            return
        self._entry.config(
            fg=(theme.RED if pending else theme.TEXT_DIM),
            highlightbackground=(theme.RED if pending else theme.BORDER_G),
        )

    def on_key_text(self, var) -> bool:
        """Commit one key write-trace: a free name moves the field, an unusable
        name stays pending and flags the entry."""
        panel = self._panel
        focus = panel.selected
        if focus is None or self._idx >= len(focus.effects):
            return False
        new = var.get()
        if new == self.key:
            self._set_pending(False)
            return False
        fields = focus.effects[self._idx].setdefault("fields", {})
        if _key_rename_pending(fields, self.key, new):
            # Pending: keep the typed text and ``self.key`` committed and
            # untouched until typing reaches a usable name.
            self._set_pending(True)
            return False
        if self.key not in fields:
            var.set(self.key)
            return False
        panel._push_undo("edit effect", touched_ids=(focus.id,), run=self._run)
        _rename_key_in_place(fields, self.key, new)
        self.key = new
        panel.focuses.mark_content_changed()
        # The cards no longer match the signature taken when they were built.
        panel._effects_sig = None
        self._set_pending(False)
        return True

    def on_value_text(self, var) -> None:
        """Forward a value write-trace to the field's last committed key."""
        self._panel._write_effect_field(self._idx, self.key, var.get())


class EffectsMixin:
    """Effects tab, effect browser and parameter-form for :class:`App`."""

    index: ModIndex
    app_config: AppConfig
    selected: Focus | None
    _undo_stack: UndoStack
    _eb_win: tk.Toplevel | None
    _effects_sig: object | None

    if TYPE_CHECKING:

        @property
        def focuses(self) -> FocusDocument: ...

        def _get_mod_suggestions(self, etype: str, fname: str) -> list[str]: ...

        def _hint(self, message: str) -> None: ...

        def _push_undo(
            self, label="action", touched_ids=None, run=None, *, tree_state=False
        ) -> None: ...

        def _invalidate_focus_list_structure(self) -> None: ...

        def _attach_autocomplete(self, entry_widget, var, get_choices_fn) -> None: ...

        def _flash_added(self, label: str) -> None: ...

        def _mk_btn(
            self,
            parent,
            text,
            cmd=None,
            fg=None,
            bg=None,
            font_size=9,
            bold=True,
            padx=10,
            pady=4,
            tip=None,
        ) -> tk.Button: ...

    def _build_sidebar_effects(self, p, _make_scroll_panel):
        # ── TAB 2: Effects ─────────────────────────────────────────────
        eff_frm_outer = _make_scroll_panel(p)
        self._sb_frm_eff = eff_frm_outer

        # A single button opens the full effect browser popup; the sidebar
        # itself stays focused on the effects you've already added.
        self._mk_btn(
            eff_frm_outer,
            tr("focus.effects.add", "+ Add Effect"),
            self._open_effect_browser,
            fg=theme.GREEN_LIGHT,
            bg=theme.GREEN_BG,
            font_size=10,
            pady=8,
        ).pack(fill="x", padx=10, pady=(10, 6))

        # ── Added effects ─────────────────────────────────────────────
        tk.Frame(eff_frm_outer, bg=theme.BORDER_G, height=1).pack(
            fill="x", padx=10, pady=(2, 0)
        )
        tk.Label(
            eff_frm_outer,
            text=tr("focus.effects.added", "  ADDED EFFECTS"),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "bold"),
            anchor="w",
            padx=10,
        ).pack(fill="x", pady=(6, 2))

        # Container for effect cards (referenced by _refresh_effects).
        self._eff_box = tk.Frame(eff_frm_outer, bg=theme.BG_PANEL)
        self._eff_box.pack(fill="x", padx=10, pady=(0, 8))

    def _center_window(self, win, w=None, h=None, over=None):
        """Position a Toplevel centered on screen (or centered over `over`)."""
        win.update_idletasks()
        if not w:
            w = win.winfo_width() if win.winfo_width() > 1 else win.winfo_reqwidth()
        if not h:
            h = win.winfo_height() if win.winfo_height() > 1 else win.winfo_reqheight()
        if over is not None and over.winfo_exists() and over.winfo_width() > 1:
            x = over.winfo_rootx() + (over.winfo_width() - w) // 2
            y = over.winfo_rooty() + (over.winfo_height() - h) // 2
        else:
            x = (win.winfo_screenwidth() - w) // 2
            y = (win.winfo_screenheight() - h) // 2
        win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")

    def _open_effect_browser(self):
        """Popup browser: categories + searchable effect cards. Picking a card
        opens a parameter form for that effect."""
        if not self.selected:
            self._hint(tr("dialog.select_focus_first", "Select a focus first."))
            return
        existing = self._eb_win
        if existing is not None and existing.winfo_exists():
            existing.deiconify()
            existing.lift()
            existing.focus_force()
            return

        win = tk.Toplevel(cast(tk.Misc, self))
        self._eb_win = win
        win.title(tr("focus.effects.browser_title", "Add Effect"))
        win.configure(bg=theme.BG_DARK)
        win.geometry("720x560")
        win.minsize(560, 380)
        win.transient(cast(tk.Wm, self))

        cats = ["All"] + list(EFFECT_CATS)

        # ── Search row ─────────────────────────────────────────────
        top = tk.Frame(win, bg=theme.BG_DARK)
        top.pack(fill="x", padx=12, pady=(12, 8))
        tk.Label(
            top,
            text="🔍",
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 12),
        ).pack(side="left", padx=(0, 6))
        search_var = tk.StringVar()
        search = tk.Entry(
            top,
            textvariable=search_var,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 11),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        search.pack(side="left", fill="x", expand=True, ipady=6)

        # ── Body: categories | effect cards ────────────────────────
        body = tk.Frame(win, bg=theme.BG_DARK)
        body.pack(fill="both", expand=True, padx=12)

        cat_lb = tk.Listbox(
            body,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            selectbackground=theme.SEL_BG,
            selectforeground=theme.GOLD_LT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            font=(theme.UI_FONT, 10),
            width=18,
            activestyle="none",
            exportselection=False,
        )
        cat_lb.pack(side="left", fill="y")
        for c in cats:
            cat_lb.insert("end", c)
        cat_lb.selection_set(0)

        card_wrap = tk.Frame(body, bg=theme.BG_DARK)
        card_wrap.pack(side="left", fill="both", expand=True, padx=(10, 0))
        card_cv = tk.Canvas(card_wrap, bg=theme.BG_PANEL, highlightthickness=0)
        card_sb = ThemedScrollbar(card_wrap, orient="vertical", command=card_cv.yview)
        card_holder = tk.Frame(card_cv, bg=theme.BG_PANEL)
        card_win = card_cv.create_window((0, 0), window=card_holder, anchor="nw")
        card_cv.configure(yscrollcommand=card_sb.set)
        card_holder.bind(
            "<Configure>", lambda e: card_cv.configure(scrollregion=card_cv.bbox("all"))
        )
        card_cv.bind(
            "<Configure>", lambda e: card_cv.itemconfig(card_win, width=e.width)
        )

        def _wheel(e):
            card_cv.yview_scroll(int(-1 * (e.delta / 120)), "units")

        card_cv.bind("<MouseWheel>", _wheel)
        card_sb.pack(side="right", fill="y")
        card_cv.pack(side="left", fill="both", expand=True)

        # ── Footer ─────────────────────────────────────────────────
        foot = tk.Frame(win, bg=theme.BG_DARK)
        foot.pack(fill="x", padx=12, pady=12)
        status = tk.Label(
            foot, text="", bg=theme.BG_DARK, fg=theme.TEXT_DIM, font=(theme.UI_FONT, 9)
        )
        status.pack(side="left")
        self._eb_status = status
        self._mk_btn(foot, tr("common.close", "Close"), win.destroy).pack(side="right")

        def _cur_cat():
            sel = cat_lb.curselection()
            return cats[sel[0]] if sel else "All"

        CAP = 60

        def _refill(*_):
            for w in card_holder.winfo_children():
                w.destroy()
            q = search_var.get().lower().strip()
            cat = _cur_cat()
            shown = 0
            total = 0
            for k, v in EFFECT_DEFS.items():
                if cat != "All" and v.get("cat") != cat:
                    continue
                if q and q not in k.lower() and q not in v["label"].lower():
                    continue
                total += 1
                if shown < CAP:
                    self._eff_browser_card(card_holder, k, v, _wheel)
                    shown += 1
            if total == 0:
                tk.Label(
                    card_holder,
                    text=tr("focus.effects.none_found", "No effects found"),
                    bg=theme.BG_PANEL,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 10, "italic"),
                    anchor="w",
                ).pack(fill="x", padx=6, pady=8)
            elif total > CAP:
                tk.Label(
                    card_holder,
                    text=tr(
                        "focus.effects.more",
                        "+{n} more — refine your search",
                        n=total - CAP,
                    ),
                    bg=theme.BG_PANEL,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 9, "italic"),
                    anchor="w",
                ).pack(fill="x", padx=6, pady=(4, 8))
            card_cv.yview_moveto(0)
            status.config(text=tr("focus.effects.count", "{n} effect(s)", n=total))

        cat_lb.bind("<<ListboxSelect>>", _refill)
        search_var.trace_add("write", _refill)
        win.bind("<Escape>", lambda e: win.destroy())

        _refill()
        self._center_window(win, 720, 560)
        search.focus_set()

    def _effect_desc(self, defn):
        """A short human explanation of an effect from its note / field hints."""
        note = defn.get("_note")
        if note:
            return note
        fields = defn.get("fields", [])
        if not fields:
            return tr("focus.effects.no_params", "No parameters.")
        if len(fields) == 1 and fields[0][3]:
            return fields[0][3]
        return tr(
            "focus.effects.params_list",
            "Parameters: {p}",
            p=", ".join(f[0] for f in fields),
        )

    def _eff_browser_card(self, parent, key, defn, on_wheel=None):
        """A clickable effect card that opens the parameter form for `key`."""
        card = tk.Frame(
            parent,
            bg=theme.BG_CARD,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        card.pack(fill="x", padx=4, pady=3)
        head = tk.Frame(card, bg=theme.BG_CARD)
        head.pack(fill="x", padx=8, pady=(6, 0))
        lbl_name = tk.Label(
            head,
            text=defn["label"],
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 10, "bold"),
            anchor="w",
        )
        lbl_name.pack(side="left")
        lbl_cat = tk.Label(
            head,
            text=defn.get("cat", ""),
            bg=theme.BG_CARD,
            fg=theme.BLUE,
            font=(theme.UI_FONT, 7, "bold"),
            anchor="e",
        )
        lbl_cat.pack(side="right")
        lbl_code = tk.Label(
            card,
            text=key,
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
        )
        lbl_code.pack(fill="x", padx=8)
        lbl_desc = tk.Label(
            card,
            text=self._effect_desc(defn),
            bg=theme.BG_CARD,
            fg=theme.TEXT_MUTED,
            font=(theme.UI_FONT, 8),
            anchor="w",
            justify="left",
            wraplength=380,
        )
        lbl_desc.pack(fill="x", padx=8, pady=(1, 6))

        cells = [card, head, lbl_name, lbl_cat, lbl_code, lbl_desc]

        def _set_bg(color):
            for w in cells:
                try:
                    w.config(bg=color)
                except tk.TclError:
                    pass

        def _open(_=None):
            self._open_effect_params(key)

        for w in cells:
            w.config(cursor="hand2")
            w.bind("<Button-1>", _open)
            w.bind("<Enter>", lambda e: _set_bg(theme.BG_HOVER))
            w.bind("<Leave>", lambda e: _set_bg(theme.BG_CARD))
            if on_wheel is not None:
                w.bind("<MouseWheel>", on_wheel)

    def _open_effect_params(self, key):
        """Popup form for one effect's parameters; confirms add to the focus."""
        defn = EFFECT_DEFS.get(key, {})
        fields = defn.get("fields", [])
        # No-parameter effects are added straight away.
        if not fields:
            self._add_effect_type(key)
            self._flash_added(defn.get("label", key))
            return

        pop = tk.Toplevel(cast(tk.Misc, self))
        pop.title(defn.get("label", key))
        pop.configure(bg=theme.BG_DARK)
        parent = (
            self._eb_win
            if self._eb_win is not None and self._eb_win.winfo_exists()
            else self
        )
        pop.transient(cast(tk.Wm, parent))
        pop.resizable(False, False)

        tk.Label(
            pop,
            text=defn.get("label", key),
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 12, "bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 0))
        tk.Label(
            pop,
            text=key,
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            anchor="w",
        ).pack(fill="x", padx=14)
        note = defn.get("_note")
        if note:
            tk.Label(
                pop,
                text=note,
                bg=theme.BG_DARK,
                fg=theme.TEXT_MUTED,
                font=(theme.UI_FONT, 9),
                anchor="w",
                justify="left",
                wraplength=380,
            ).pack(fill="x", padx=14, pady=(4, 0))
        tk.Frame(pop, bg=theme.BORDER_G, height=1).pack(fill="x", padx=14, pady=(8, 4))

        form = tk.Frame(pop, bg=theme.BG_DARK)
        form.pack(fill="both", expand=True, padx=14, pady=4)
        getters = {}
        for fname, wtype, default, hint in fields:
            row = tk.Frame(form, bg=theme.BG_DARK)
            row.pack(fill="x", pady=4)
            tk.Label(
                row,
                text=fname,
                bg=theme.BG_DARK,
                fg=theme.TEXT,
                font=(theme.UI_FONT, 9, "bold"),
                anchor="w",
            ).pack(fill="x")
            if wtype.startswith("dropdown:"):
                opts = wtype.split(":", 1)[1].split(",")
                var = tk.StringVar(value=default if default in opts else opts[0])
                om = tk.OptionMenu(row, var, *opts)
                om.config(
                    bg=theme.BG_CARD,
                    fg=theme.TEXT,
                    activebackground=theme.BG_HOVER,
                    font=(theme.UI_FONT, 10),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    anchor="w",
                )
                om["menu"].config(
                    bg=theme.BG_CARD,
                    fg=theme.TEXT,
                    activebackground=theme.SEL_BG,
                    font=(theme.UI_FONT, 10),
                )
                om.pack(fill="x", pady=(2, 0))
                getters[fname] = var.get
            else:
                var = tk.StringVar(value=default)
                ent = tk.Entry(
                    row,
                    textvariable=var,
                    bg=theme.BG_CARD,
                    fg=theme.TEXT,
                    insertbackground=theme.BLUE,
                    font=(theme.UI_FONT, 10),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                )
                ent.pack(fill="x", ipady=3, pady=(2, 0))
                getters[fname] = var.get
            if hint:
                tk.Label(
                    row,
                    text=hint,
                    bg=theme.BG_DARK,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8, "italic"),
                    anchor="w",
                    justify="left",
                    wraplength=380,
                ).pack(fill="x")

        footer = tk.Frame(pop, bg=theme.BG_DARK)
        footer.pack(fill="x", padx=14, pady=(6, 12))

        def _confirm(_=None):
            values = {fn: g() for fn, g in getters.items()}
            self._add_effect_type(key, values)
            self._flash_added(defn.get("label", key))
            pop.destroy()

        self._mk_btn(footer, tr("common.cancel", "Cancel"), pop.destroy).pack(
            side="right"
        )
        self._mk_btn(
            footer,
            tr("focus.effects.add_this", "＋  Add Effect"),
            _confirm,
            fg=theme.GREEN_LIGHT,
            bg=theme.GREEN_BG,
        ).pack(side="right", padx=(0, 8))
        pop.bind("<Return>", _confirm)
        pop.bind("<Escape>", lambda e: pop.destroy())
        self._center_window(pop, over=parent if parent is not self else None)

        def _grab():
            try:
                if pop.winfo_exists() and not grab_when_visible(pop):
                    return
            except tk.TclError:
                pass  # window not viewable yet — modality is a nicety, skip

        pop.after(50, _grab)

    def _add_effect_type(self, etype, fields=None):
        """Append an effect to the selected focus.

        `fields` (from the parameter form) overrides the per-field defaults when
        provided; otherwise the effect's defaults are used.
        """
        if not self.selected:
            self._hint(tr("dialog.select_focus_first", "Select a focus first."))
            return
        self._push_undo("add effect", touched_ids=(self.selected.id,))
        defn = EFFECT_DEFS.get(etype, {})
        if fields is None:
            fields = {fn: dv for fn, _, dv, _ in defn.get("fields", [])}
        self.selected.effects.append({"type": etype, "fields": dict(fields)})
        self.focuses.mark_content_changed()
        self._refresh_effects()
        self._invalidate_focus_list_structure()

    def _refresh_effects(self, force=False):
        effects = self.selected.effects if self.selected else []
        sig = _effects_signature(self.selected, effects)
        if (
            not force
            and self.app_config.sidebar_refresh_skip
            and self._effects_sig == sig
        ):
            return
        self._effects_sig = sig
        self._undo_stack.end_run()
        for w in self._eff_box.winfo_children():
            w.destroy()
        if not effects:
            tk.Label(
                self._eff_box,
                text=tr("common.none", "None"),
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 9, "italic"),
            ).pack(anchor="w")
            return
        for i, eff in enumerate(effects):
            self._draw_eff_card(i, eff)

    def _get_effect_suggestions(self, etype, fname):
        suggestions = _augment_character_suggestions(
            self._get_mod_suggestions(etype, fname),
            fname,
            loaded=self.index.loaded,
            character_ids=self.index.character_ids,
        )
        return _augment_scripted_suggestions(
            suggestions,
            fname,
            loaded=self.index.loaded,
            scripted_effect_ids=self.index.scripted_effect_ids,
            scripted_trigger_ids=self.index.scripted_trigger_ids,
            on_action_ids=self.index.on_action_ids,
        )

    def _draw_eff_card(self, i, eff):
        etype = eff.get("type", "")
        defn = EFFECT_DEFS.get(etype, {})
        known = bool(defn)
        label = defn.get("label", etype) if known else etype
        cat = defn.get("cat", "raw") if known else "raw"
        hdr_bg = theme.BG_DARK if known else theme.PURPLE_BG

        ef = tk.Frame(
            self._eff_box,
            bg=theme.BG_CARD,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G if known else theme.ORANGE,
        )
        ef.pack(fill="x", pady=3)
        hdr = tk.Frame(ef, bg=hdr_bg)
        hdr.pack(fill="x")
        # Accent strip + order number on the left.
        tk.Frame(hdr, bg=(theme.BLUE if known else theme.ORANGE), width=3).pack(
            side="left", fill="y"
        )
        tk.Label(
            hdr,
            text=str(i + 1),
            bg=hdr_bg,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "bold"),
            padx=6,
        ).pack(side="left")
        tk.Label(
            hdr,
            text=label,
            bg=hdr_bg,
            fg=(theme.TEXT if known else theme.ORANGE),
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
        ).pack(side="left", fill="x", expand=True, pady=4)
        tk.Label(
            hdr,
            text=cat,
            bg=hdr_bg,
            fg=(theme.BLUE if known else theme.ORANGE),
            font=(theme.UI_FONT, 7, "bold"),
            padx=6,
        ).pack(side="left")
        tk.Button(
            hdr,
            text="✕",
            command=lambda idx=i: self._rm_effect(idx),
            bg=hdr_bg,
            fg=theme.RED,
            activebackground=hdr_bg,
            activeforeground=theme.RED_LIGHT,
            relief="flat",
            font=("Georgia", 10),
            cursor="hand2",
            padx=6,
            bd=0,
            highlightthickness=0,
        ).pack(side="right", fill="y")

        def _entry_row(parent, key, val, idx, fkey):
            """Render an editable key=value row."""
            row = tk.Frame(parent, bg=theme.BG_CARD)
            row.pack(fill="x", padx=4, pady=1)
            # key label (editable only for raw effects)
            raw_row = None
            if not known:
                raw_row = _RawFieldRow(self, idx, key)
                kvar = tk.StringVar(value=key)
                ke = tk.Entry(
                    row,
                    textvariable=kvar,
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    width=12,
                )
                ke.pack(side="left", ipady=2, padx=(0, 2))
                raw_row.attach(ke)
                kvar.trace_add(
                    "write",
                    lambda *a, r=raw_row, kv=kvar: r.on_key_text(kv),
                )
            else:
                tk.Label(
                    row,
                    text=f"{key}:",
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=("Georgia", 8),
                    width=14,
                    anchor="w",
                ).pack(side="left")
            # Value entry. Dict and list values on a raw row are read-only:
            # an edit would store a flat string and export as invalid script.
            structured = raw_row is not None and isinstance(val, (list, dict))
            vvar = tk.StringVar(
                value=str(val) if not isinstance(val, dict) else json.dumps(val)
            )
            ve = tk.Entry(
                row,
                textvariable=vvar,
                bg=theme.BG_CARD,
                fg=(theme.TEXT_DIM if structured else theme.TEXT),
                insertbackground=theme.BLUE,
                font=(theme.UI_FONT, 10),
                relief="flat",
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
                state=("readonly" if structured else "normal"),
            )
            ve.pack(side="left", fill="x", expand=True, ipady=2, padx=2)
            if raw_row is not None and not structured:
                # Value binding goes through the row to the last committed key.
                vvar.trace_add(
                    "write",
                    lambda *a, r=raw_row, v=vvar: r.on_value_text(v),
                )
            elif raw_row is None:
                vvar.trace_add(
                    "write",
                    lambda *a, efidx=idx, fn=fkey, v=vvar: self._live_eff_field(
                        efidx, fn, v
                    ),
                )

        if known:
            # Render structured fields from EFFECT_DEFS
            for fname, wtype, default, hint in defn.get("fields", []):
                saved = eff.get("fields", {}).get(fname, default)
                ff = tk.Frame(ef, bg=theme.BG_CARD)
                ff.pack(fill="x", padx=6, pady=1)
                tk.Label(
                    ff,
                    text=f"{fname}:",
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 9),
                    width=10,
                    anchor="w",
                ).pack(side="left")
                if wtype == "multiline":
                    t = tk.Text(
                        ff,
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
                    t.insert("1.0", saved)
                    t.pack(side="left", fill="x", expand=True, ipady=2)
                    t.bind(
                        "<KeyRelease>",
                        lambda e, idx=i, fn=fname, tw=t: self._live_eff_text(
                            idx, fn, tw
                        ),
                    )
                elif wtype.startswith("dropdown:"):
                    opts = wtype.split(":")[1].split(",")
                    var = tk.StringVar(value=saved if saved in opts else opts[0])
                    om = tk.OptionMenu(ff, var, *opts)
                    om.config(
                        bg=theme.BG_CARD,
                        fg=theme.TEXT,
                        activebackground=theme.BORDER_G,
                        font=(theme.UI_FONT, 9),
                        relief="flat",
                        highlightthickness=1,
                        highlightbackground=theme.BORDER_G,
                        anchor="w",
                    )
                    om["menu"].config(
                        bg=theme.BG_CARD,
                        fg=theme.TEXT,
                        activebackground=theme.BORDER_G,
                        font=(theme.UI_FONT, 9),
                    )
                    om.pack(side="left", padx=2, fill="x", expand=True)
                    var.trace_add(
                        "write",
                        lambda *a, idx=i, fn=fname, v=var: self._live_eff_field(
                            idx, fn, v
                        ),
                    )
                else:
                    var = tk.StringVar(value=saved)
                    suggestions = self._get_effect_suggestions(etype, fname)
                    ent = tk.Entry(
                        ff,
                        textvariable=var,
                        bg=theme.BG_CARD,
                        fg=theme.TEXT,
                        insertbackground=theme.BLUE,
                        font=(theme.UI_FONT, 10),
                        relief="flat",
                        highlightthickness=1,
                        highlightbackground=theme.BORDER_G,
                    )
                    ent.pack(side="left", padx=2, ipady=2, fill="x", expand=True)
                    var.trace_add(
                        "write",
                        lambda *a, idx=i, fn=fname, v=var: self._live_eff_field(
                            idx, fn, v
                        ),
                    )
                    # Wire autocomplete if mod has data for this field
                    if suggestions or self.index.loaded:
                        self._attach_autocomplete(
                            ent,
                            var,
                            lambda et=etype, fn=fname: self._get_effect_suggestions(
                                et, fn
                            ),
                        )
                if hint:
                    hl = tk.Label(
                        ff,
                        text="?",
                        bg=theme.BG_CARD,
                        fg=theme.TEXT_DIM,
                        font=(theme.UI_FONT, 8),
                        cursor="question_arrow",
                    )
                    hl.pack(side="left", padx=2)
                    hl.bind("<Enter>", lambda e, h=hint: self._hint(h))
                    hl.bind(
                        "<Leave>",
                        lambda e: self._hint(
                            tr(
                                "hint.canvas_controls",
                                "Right-click canvas to place a focus  -  "
                                "Ctrl+drag to pan  -  Scroll to zoom",
                            )
                        ),
                    )
        else:
            # Unknown / imported effect — show raw key=value fields as editable entries
            fields = eff.get("fields", {})
            # _raw_block: verbatim HOI4 code — show as editable multiline code box
            if etype == "_raw_block":
                raw_val = fields.get("raw", "")
                tk.Label(
                    ef,
                    text=tr(
                        "focus.effects.raw_imported",
                        "  raw HOI4  (imported verbatim - editable):",
                    ),
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8, "italic"),
                ).pack(anchor="w", padx=6, pady=(2, 0))
                raw_txt = tk.Text(
                    ef,
                    bg=theme.BG_DARK,
                    fg=theme.GREEN_PALE,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.ORANGE,
                    height=max(2, min(raw_val.count("\n") + 2, 8)),
                    wrap="none",
                )
                raw_txt.insert("1.0", raw_val)
                raw_txt.pack(fill="x", padx=6, pady=(0, 4))
                raw_txt.bind(
                    "<KeyRelease>",
                    lambda e, efidx=i, tw=raw_txt: self._live_raw_block(efidx, tw),
                )
            elif not fields:
                tk.Label(
                    ef,
                    text=tr(
                        "focus.effects.no_fields", "  (no fields - exported as-is)"
                    ),
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=("Georgia", 8, "italic"),
                ).pack(anchor="w", padx=6)
            else:
                for fkey, fval in list(fields.items()):
                    if fkey.startswith("_"):
                        continue
                    _entry_row(ef, fkey, fval, i, fkey)

            # add-field button for raw effects
            tk.Button(
                ef,
                text=tr("focus.effects.add_field", "+ add field"),
                command=lambda idx=i: self._add_raw_effect_field(idx),
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                relief="flat",
                font=(theme.UI_FONT, 8),
                cursor="hand2",
                pady=1,
            ).pack(anchor="w", padx=6, pady=(0, 3))

    def _rm_effect(self, idx):
        if not self.selected:
            return
        self._push_undo("remove effect", touched_ids=(self.selected.id,))
        self.selected.effects.pop(idx)
        self.focuses.mark_content_changed()
        self._refresh_effects()
        self._invalidate_focus_list_structure()

    def _live_eff_field(self, idx, fname, var):
        self._write_effect_field(idx, fname, var.get())

    def _live_eff_text(self, idx, fname, tw):
        self._write_effect_field(idx, fname, tw.get("1.0", "end-1c"))

    def _live_raw_block(self, idx, tw):
        """Store the stripped raw block text.

        A key release that changes nothing pushes no entry; imported text may
        carry trailing whitespace. No canvas redraw: mid-edit it resets zoom
        and draws phantom arrows.
        """
        focus = self.selected
        if not focus or idx >= len(focus.effects):
            return
        text = tw.get("1.0", "end-1c").strip()
        if text == focus.effects[idx].get("fields", {}).get("raw", "").strip():
            return
        self._write_effect_field(idx, "raw", text)

    def _rename_effect_key(self, idx, old, new):
        focus = self.selected
        if not focus or idx >= len(focus.effects):
            return
        fields = focus.effects[idx].get("fields", {})
        if new == old or old not in fields:
            return
        self._push_undo("rename effect field", touched_ids=(focus.id,))
        fields[new] = fields.pop(old)
        self.focuses.mark_content_changed()
        self._effects_sig = None

    def _add_raw_effect_field(self, idx):
        focus = self.selected
        if not focus or idx >= len(focus.effects):
            return
        self._push_undo("add effect field", touched_ids=(focus.id,))
        fields = focus.effects[idx].setdefault("fields", {})
        fields[_next_unused_raw_key(fields)] = "value"
        self.focuses.mark_content_changed()
        self._refresh_effects()

    def _write_effect_field(self, idx, fname, value):
        """Store a typed value; one undo entry per run in the same field."""
        focus = self.selected
        if not focus or idx >= len(focus.effects):
            return
        fields = focus.effects[idx].setdefault("fields", {})
        if fname in fields and fields[fname] == value:
            return
        self._push_undo(
            "edit effect", touched_ids=(focus.id,), run=(focus.id, idx, fname)
        )
        fields[fname] = value
        self.focuses.mark_content_changed()
        # The cards no longer match the signature taken when they were built.
        self._effects_sig = None
