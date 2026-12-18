# ruff: noqa: E501, F821, UP031, E741, B007, B008, B023, S311
# This file was extracted from hoi4_content_maker.py. The wizard body
# retains the original monolith's style (long lines, ambiguous names,
# percent-format strings, nested helpers referenced before def). Tightening
# any of this is a separate refactor.

"""MD Additional Income wizard."""

import json
import os
import tkinter as tk
from tkinter import messagebox

from hoi4cm.core import read_file_with_encoding, sanitize_component, tr
from hoi4cm.core.paths import separate_line_append
from hoi4cm.ui import (
    theme,
)
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.widgets import grab_when_visible
from hoi4cm.wizards import _generators
from hoi4cm.wizards._shared import (
    _LOC_KEY_RE,
    notifying_workspace_files,
    svar_get,
)


def collect_additional_income_state(svars):
    """Collect additional-income wizard fields into plain strings.

    ``svars`` maps field names to ``tk.StringVar``-like objects
    (``.get()``). The returned dict is what ``_apply`` needs after
    stripping and normalising (``country_tag`` upper-cased, ``idea_id``
    sanitisation left to the caller).
    """

    def _get(key, default=""):
        return svar_get(svars.get(key) if isinstance(svars, dict) else None, default)

    return {
        "idea_id": _get("idea_id").strip(),
        "country_tag": _get("country_tag").strip().upper(),
        "variable_name": _get("variable_name").strip(),
        "amount": _get("amount").strip(),
        "tooltip_key": _get("tooltip_key").strip(),
        "spirit_name": _get("spirit_name").strip(),
        "spirit_desc": _get("spirit_desc").strip(),
        "tooltip_text": _get("tooltip_text").strip(),
        "mode": _get("mode", "wire_only"),
        "formula_type": _get("formula_type", "fixed"),
    }


def _save_tooltip_localisation(app, idea_id, tooltip_key, tooltip_text):
    """Append a missing additional-income tooltip and return its status lines."""
    output_lines = []
    loc_target = app.app_config.loc_target
    selected_loc = bool(app.edit_loc_file)
    loc_path = (
        app.edit_loc_file
        if selected_loc
        else os.path.join(
            app.index.root,
            "localisation",
            loc_target.dirname(),
            loc_target.filename(idea_id),
        )
    )
    try:
        existing_keys = set()
        loc_encoding = "utf-8-sig"
        loc_text = ""
        loc_exists = os.path.isfile(loc_path)
        if selected_loc and not loc_exists:
            raise OSError("selected localisation file no longer exists")
        if loc_exists:
            loc_text, loc_encoding = read_file_with_encoding(loc_path)
            if loc_text is None or loc_encoding is None:
                raise OSError("localisation file could not be read")
            for line in loc_text.splitlines():
                m = _LOC_KEY_RE.match(line)
                if m:
                    existing_keys.add(m.group(1))
        os.makedirs(os.path.dirname(loc_path), exist_ok=True)
        wf = notifying_workspace_files(
            app.index, app.index.root, app.note_mod_file_written
        )
        to_write = {}
        if tooltip_key not in existing_keys:
            to_write[tooltip_key] = tooltip_text
        if not loc_exists:
            wf.write_text(loc_path, loc_target.header() + "\n", encoding=loc_encoding)
        if to_write:
            wf.append_text(
                loc_path,
                separate_line_append(
                    loc_text,
                    "".join(
                        f" {k}: {json.dumps(v, ensure_ascii=False)}\n"
                        for k, v in to_write.items()
                    ),
                ),
                encoding=loc_encoding,
            )
            output_lines.append(
                f"✅ {os.path.relpath(loc_path, app.index.root)}  — wrote tooltip localisation"
            )
    except (OSError, ValueError, UnicodeDecodeError, RuntimeError) as exc:
        output_lines.append(f"❌ Tooltip localisation: {exc}")

    return output_lines


def open_additional_income_wizard(app):
    """MD Additional Income Wizard — creates/links a spirit and wires up all 3 money system files."""
    if not app.index.is_md:
        return
    win = tk.Toplevel(app)
    win.title(tr("wizard.additional_income.title", "MD Additional Income Wizard"))
    win.configure(bg=theme.BG_DARK)
    win.geometry(f"880x{min(800, win.winfo_screenheight() - 80)}")
    win.resizable(True, True)
    grab_when_visible(win)

    # ── Header ───────────────────────────────────────────────────────────
    hdr = tk.Frame(win, bg=theme.GREEN_BG_DIM, pady=8)
    hdr.pack(fill="x")
    tk.Label(
        hdr,
        text=tr("wizard.additional_income.header", "Additional Income Wizard"),
        bg=theme.GREEN_BG_DIM,
        fg=theme.GREEN_LIGHT,
        font=(theme.UI_FONT, 13, "bold"),
    ).pack(side="left", padx=12)
    tk.Label(
        hdr,
        text=tr(
            "wizard.additional_income.subtitle",
            "Wires up 00_money_system.txt · money_scripted_localization.txt · {filename}",
            filename=app.app_config.loc_target.filename("MD_money"),
        ),
        bg=theme.GREEN_BG_DIM,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
    ).pack(side="left", padx=4)
    tk.Button(
        hdr,
        text="✕",
        command=win.destroy,
        bg=theme.GREEN_BG_DIM,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 10),
        cursor="hand2",
    ).pack(side="right", padx=10)

    # ── Scrollable body ──────────────────────────────────────────────────
    body_outer = tk.Frame(win, bg=theme.BG_DARK)
    body_outer.pack(fill="both", expand=True, padx=12, pady=8)

    def _lbl(parent, text, bold=False, dim=False):
        fg = theme.TEXT_DIM if dim else theme.TEXT
        font = (theme.UI_FONT, 9, "bold") if bold else (theme.UI_FONT, 9)
        tk.Label(
            parent, text=text, bg=theme.BG_PANEL, fg=fg, font=font, anchor="w"
        ).pack(fill="x", pady=(6, 1))

    def _field(parent, label, default, hint="", width=36):
        row = tk.Frame(parent, bg=theme.BG_PANEL)
        row.pack(fill="x", pady=2)
        tk.Label(
            row,
            text=label,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            width=22,
            anchor="w",
        ).pack(side="left")
        var = tk.StringVar(value=default)
        e = tk.Entry(
            row,
            textvariable=var,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            width=width,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            insertbackground=theme.TEXT,
        )
        e.pack(side="left", padx=4)
        if hint:
            tk.Label(
                row,
                text=hint,
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8, "italic"),
            ).pack(side="left", padx=4)
        return var

    def _sep(parent):
        tk.Frame(parent, bg=theme.BORDER_G, height=1).pack(fill="x", pady=6)

    # ── Section card ─────────────────────────────────────────────────────
    card = tk.Frame(
        body_outer,
        bg=theme.BG_PANEL,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    card.pack(fill="both", expand=True)
    # The form is taller than a laptop screen, so it scrolls (#538).
    body_cv = tk.Canvas(card, bg=theme.BG_PANEL, highlightthickness=0)
    body_sb = ThemedScrollbar(card, orient="vertical", command=body_cv.yview)
    holder = tk.Frame(body_cv, bg=theme.BG_PANEL)
    holder_win = body_cv.create_window((0, 0), window=holder, anchor="nw")
    body_cv.configure(yscrollcommand=body_sb.set)
    holder.bind(
        "<Configure>", lambda e: body_cv.configure(scrollregion=body_cv.bbox("all"))
    )
    body_cv.bind("<Configure>", lambda e: body_cv.itemconfig(holder_win, width=e.width))
    body_sb.pack(side="right", fill="y")
    body_cv.pack(side="left", fill="both", expand=True)

    def _wheel(event):
        up = getattr(event, "num", 0) == 4 or getattr(event, "delta", 0) > 0
        body_cv.yview_scroll(-3 if up else 3, "units")

    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        win.bind(seq, _wheel, add="+")
    inner = tk.Frame(holder, bg=theme.BG_PANEL)
    inner.pack(fill="both", expand=True, padx=12, pady=8)

    # ── SECTION 1: Income Source Identity ────────────────────────────────
    tk.Label(
        inner,
        text=tr("income.section.identity", "  INCOME SOURCE IDENTITY"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Frame(inner, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(2, 6))

    _lbl(
        inner,
        tr("income.hint.identity", "The idea/spirit that gates this income source."),
    )
    v_idea_id = _field(
        inner,
        tr("income.field.idea_spirit_id", "Idea / Spirit ID"),
        "HKG_free_trade_bonus",
        "e.g. HKG_free_trade_bonus",
    )
    v_country_tag = _field(
        inner,
        tr("income.field.country_tag", "Country Tag"),
        "HKG",
        tr("income.hint.country_tag", "3-letter tag, e.g. HKG"),
    )

    _sep(inner)
    tk.Label(
        inner,
        text=tr("income.section.rate", "  INCOME RATE"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Frame(inner, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(2, 6))

    _lbl(
        inner,
        tr(
            "income.hint.rate",
            "Variable and amount used inside calculate_additional_income_rate.",
        ),
    )
    v_variable_name = _field(
        inner,
        tr("income.field.variable_name", "Variable Name"),
        "HKG_trade_income_gain",
        "e.g. HKG_trade_income_gain",
    )

    # ── Formula Type ───────────────────────────────────────────────────────
    formula_var = tk.StringVar(value="fixed")
    ftype_frm = tk.Frame(inner, bg=theme.BG_PANEL)
    ftype_frm.pack(fill="x", pady=(4, 2))
    tk.Label(
        ftype_frm,
        text=tr("income.field.formula_type", "Formula Type:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        width=22,
        anchor="nw",
    ).pack(side="left", anchor="n")
    # One option per line, so the longest never runs off the window (#538).
    choices = tk.Frame(ftype_frm, bg=theme.BG_PANEL)
    choices.pack(side="left", fill="x")
    for _val, _lbl_txt in [
        ("fixed", tr("income.formula.fixed", "Fixed rate  (e.g. 0.05 = +5%)")),
        (
            "gdp_pct",
            tr("income.formula.gdp_pct", "% of GDP  (e.g. 0.004 = 0.4% GDP/week)"),
        ),
        (
            "population",
            tr(
                "income.formula.population",
                "Per-capita  (e.g. 0.00016 x population_total)",
            ),
        ),
    ]:
        tk.Radiobutton(
            choices,
            text=_lbl_txt,
            variable=formula_var,
            value=_val,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            selectcolor=theme.BG_CARD,
            font=(theme.UI_FONT, 9),
            activebackground=theme.BG_PANEL,
        ).pack(anchor="w", padx=6)

    # Dynamic hint label below formula selector
    hint_lbl = tk.Label(
        inner,
        text="",
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        anchor="w",
    )
    hint_lbl.pack(fill="x", padx=4, pady=(0, 4))

    _FORMULA_HINTS = {
        "fixed": tr(
            "income.formula_hint.fixed",
            "Amount = fixed rate added to additional_income_rate.  e.g. 0.05",
        ),
        "gdp_pct": tr(
            "income.formula_hint.gdp_pct",
            "Amount = multiplier applied to gdp_total each week.  e.g. 0.004 (~20% of GDP/year)",
        ),
        "population": tr(
            "income.formula_hint.population",
            "Amount = multiplier applied to population_total.  e.g. 0.00016 (~$160 per million people)",
        ),
    }

    def _update_hint(*_):
        hint_lbl.config(text="  " + _FORMULA_HINTS.get(formula_var.get(), ""))

    formula_var.trace_add("write", _update_hint)
    _update_hint()

    v_amount = _field(
        inner,
        tr("income.field.amount_multiplier", "Amount / Multiplier"),
        "0.05",
        tr("income.hint.amount_multiplier", "value depends on formula type above"),
    )
    v_tooltip_key = _field(
        inner,
        tr("income.field.tooltip_key", "Tooltip Key"),
        "HKG_trade_income_TT",
        tr("income.hint.tooltip_key", "shown in spirit modifier section"),
    )

    _sep(inner)
    tk.Label(
        inner,
        text=tr(
            "income.section.spirit_details",
            "  SPIRIT / IDEA DETAILS  (for the idea file)",
        ),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Frame(inner, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(2, 6))

    _lbl(
        inner,
        tr(
            "income.hint.spirit_details",
            "These fill the localisation and idea block. You can edit the generated file after.",
        ),
    )
    v_spirit_name = _field(
        inner,
        tr("income.field.spirit_display_name", "Spirit Display Name"),
        "Free Trade Bonus",
        tr("income.hint.shown_in_game", "shown in-game"),
    )
    v_spirit_desc = _field(
        inner,
        tr("income.field.spirit_description", "Spirit Description"),
        "Our open trade policies generate additional government revenue.",
        "",
        width=48,
    )

    _sep(inner)
    tk.Label(
        inner,
        text=tr("income.section.tooltip_text", "  LOCALISATION TOOLTIP TEXT"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Frame(inner, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(2, 6))

    _lbl(
        inner,
        tr(
            "income.hint.tooltip_text",
            "Text shown in the Additional Income Revenues tooltip breakdown.",
        ),
    )
    v_tooltip_text = _field(
        inner,
        tr("income.field.tooltip_display_text", "Tooltip Display Text"),
        "+5% Additional Income from Free Trade",
        "",
        width=48,
    )

    _sep(inner)

    # ── file status display ───────────────────────────────────────────────
    status_frm = tk.Frame(
        inner,
        bg=theme.BG_DEEP,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    status_frm.pack(fill="x", pady=4)
    status_lbl = tk.Label(
        status_frm,
        text=tr(
            "income.status.load_mod_first",
            "  Load a mod first to enable automatic file editing.",
        ),
        bg=theme.BG_DEEP,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        anchor="w",
        justify="left",
        wraplength=620,
    )
    status_lbl.pack(fill="x", padx=6, pady=4)

    def _refresh_status():
        if not app.index.loaded or not app.index.root:
            status_lbl.config(
                text=tr(
                    "income.status.no_mod_loaded",
                    "  !  No mod loaded - load your mod first.",
                ),
                fg=theme.ORANGE,
            )
            return
        app.index.rescan_md_money(app.app_config.loc_language)
        lines = []
        lines.append(f"  Mod: {app.index.root}")
        lines.append(
            f"  00_money_system.txt       {'✅ found' if app.index.md_money_system_file else '❌ not found'}"
        )
        lines.append(
            "  money_scripted_loc.txt    "
            + (
                "✅ found  — " + os.path.basename(app.index.md_money_scripted_loc_file)
                if app.index.md_money_scripted_loc_file
                else "❌ not found (will create)"
            )
        )
        lines.append(
            f"  {app.app_config.loc_target.filename('MD_money')}    "
            f"{'✅ found' if app.index.md_money_yml_file else '❌ not found (will create)'}"
        )
        status_lbl.config(text="\n".join(lines), fg=theme.TEXT_DIM)

    _refresh_status()
    tk.Button(
        inner,
        text=tr("income.refresh_file_status", "Refresh File Status"),
        command=_refresh_status,
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        relief="flat",
        padx=6,
        pady=2,
        cursor="hand2",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(anchor="e", pady=(2, 0))

    # ── Mode: create new spirit OR just wire existing ─────────────────────
    _sep(inner)
    mode_var = tk.StringVar(value="wire_only")
    mode_frm = tk.Frame(inner, bg=theme.BG_PANEL)
    mode_frm.pack(fill="x", pady=2)
    tk.Label(
        mode_frm,
        text=tr("income.field.action", "Action:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        width=22,
        anchor="w",
    ).pack(side="left")
    tk.Radiobutton(
        mode_frm,
        text=tr(
            "income.action.wire_only",
            "Wire up money system files only (spirit already exists)",
        ),
        variable=mode_var,
        value="wire_only",
        bg=theme.BG_PANEL,
        fg=theme.TEXT,
        selectcolor=theme.BG_CARD,
        font=(theme.UI_FONT, 9),
        activebackground=theme.BG_PANEL,
    ).pack(side="left", padx=4)
    tk.Radiobutton(
        mode_frm,
        text=tr("income.action.also_spirit", "Also generate spirit code snippet"),
        variable=mode_var,
        value="also_spirit",
        bg=theme.BG_PANEL,
        fg=theme.TEXT,
        selectcolor=theme.BG_CARD,
        font=(theme.UI_FONT, 9),
        activebackground=theme.BG_PANEL,
    ).pack(side="left", padx=4)

    # ── Results area ──────────────────────────────────────────────────────
    result_frm = tk.Frame(
        inner,
        bg=theme.BG_DEEP,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    result_frm.pack(fill="both", expand=True, pady=(6, 0))
    result_txt = tk.Text(
        result_frm,
        bg=theme.BG_DEEP,
        fg=theme.GREEN_PALE,
        font=(theme.MONO_FONT, 8),
        relief="flat",
        height=8,
        state="disabled",
        wrap="word",
    )
    result_sb = ThemedScrollbar(result_frm, orient="vertical", command=result_txt.yview)
    result_txt.config(yscrollcommand=result_sb.set)
    result_sb.pack(side="right", fill="y")
    result_txt.pack(fill="both", expand=True, padx=4, pady=4)

    def _set_result(text, color=theme.GREEN_PALE):
        result_txt.config(state="normal")
        result_txt.delete("1.0", "end")
        result_txt.insert("1.0", text)
        result_txt.config(fg=color, state="disabled")
        body_cv.yview_moveto(1.0)

    # ── Apply button ──────────────────────────────────────────────────────
    def _apply():
        state = collect_additional_income_state(
            {
                "idea_id": v_idea_id,
                "country_tag": v_country_tag,
                "variable_name": v_variable_name,
                "amount": v_amount,
                "tooltip_key": v_tooltip_key,
                "spirit_name": v_spirit_name,
                "spirit_desc": v_spirit_desc,
                "tooltip_text": v_tooltip_text,
                "mode": mode_var,
                "formula_type": formula_var,
            }
        )
        idea_id = state["idea_id"]
        country_tag = state["country_tag"]
        variable_name = state["variable_name"]
        amount = state["amount"]
        tooltip_key = state["tooltip_key"]
        spirit_name = state["spirit_name"]
        spirit_desc = state["spirit_desc"]
        tooltip_text = state["tooltip_text"]
        mode = state["mode"]
        formula_type = state["formula_type"]

        if not idea_id or not variable_name or not amount or not tooltip_key:
            messagebox.showwarning(
                tr("dialog.missing_fields.title", "Missing Fields"),
                tr(
                    "income.dialog.missing_fields.body",
                    "Please fill in Idea ID, Variable Name, Amount, and Tooltip Key.",
                ),
                parent=win,
            )
            return

        # idea_id becomes an output filename below — keep it a safe segment.
        idea_id = sanitize_component(idea_id, fallback="new_idea")

        if not app.index.loaded or not app.index.root:
            messagebox.showwarning(
                tr("dialog.no_mod_loaded.title", "No Mod Loaded"),
                tr(
                    "income.dialog.no_mod_loaded.body",
                    "Load your mod first (File > Load Mod) so the tool can edit the money system files.",
                ),
                parent=win,
            )
            return

        output_lines = []

        # ── Run the 3-file writer ─────────────────────────────────────
        saved, errs = app._apply_md_additional_income(
            idea_id, variable_name, amount, tooltip_key, formula_type=formula_type
        )
        output_lines.append("── Money System Files ──────────────────────")
        output_lines.extend(saved)
        if errs:
            output_lines.append("")
            output_lines.append("⚠ Warnings / manual steps:")
            output_lines.extend(errs)

        # ── Also write localisation for tooltip ──────────────────────
        if tooltip_text and tooltip_key:
            output_lines.extend(
                _save_tooltip_localisation(app, idea_id, tooltip_key, tooltip_text)
            )

        # ── Generate spirit code snippet ──────────────────────────────
        if mode == "also_spirit":
            output_lines.append("")
            output_lines.append(
                "── Spirit Code Snippet (paste into your ideas file) ──"
            )
            snippet = _generators.build_income_spirit_snippet(
                idea_id=idea_id,
                country_tag=country_tag,
                variable_name=variable_name,
                tooltip_key=tooltip_key,
                spirit_name=spirit_name,
                spirit_desc=spirit_desc,
            )
            output_lines.append(snippet)

            # Copy to clipboard
            win.clipboard_clear()
            win.clipboard_append(snippet)
            output_lines.append("(Spirit snippet copied to clipboard)")

        _set_result(
            "\n".join(output_lines), theme.GREEN_LIGHT if not errs else theme.ORANGE
        )

    btn_row = tk.Frame(win, bg=theme.BG_DARK)
    # Packed ahead of the body, so a short window clips the body, never this button.
    btn_row.pack(side="bottom", fill="x", padx=12, pady=(0, 8), before=body_outer)
    tk.Button(
        btn_row,
        text=tr("income.apply_wire_money", "Apply - Wire Up Money System Files"),
        command=_apply,
        bg=theme.GREEN_BG,
        fg=theme.GREEN_LIGHT,
        font=(theme.UI_FONT, 10, "bold"),
        relief="flat",
        pady=8,
        cursor="hand2",
        highlightthickness=0,
    ).pack(fill="x")
