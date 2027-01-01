"""MD Additional Income wizard."""

import os
import tkinter as tk
from tkinter import messagebox

from hoi4cm.core import (
    read_file,
    sanitize_component,
    tr,
)
from hoi4cm.script.syntax import tokenize
from hoi4cm.ui import (
    theme,
)
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.widgets import grab_when_visible
from hoi4cm.wizards import _generators
from hoi4cm.wizards._fields import text_field
from hoi4cm.wizards._income import (
    income_doubts,
    income_labels,
    income_problems,
    with_placeholders,
)
from hoi4cm.wizards._layout import WizardLayout, preview_header, script_preview
from hoi4cm.wizards._shared import (
    notifying_workspace_files,
    svar_get,
)
from hoi4cm.wizards._texts import TextChanges, save_texts


def collect_additional_income_state(svars):
    """Collect additional-income wizard fields into plain strings.

    ``svars`` maps field names to ``tk.StringVar``-like objects
    (``.get()``). The returned dict is what ``_apply`` needs after
    stripping and normalising (``country_tag`` upper-cased).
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
    """Write the text of an income to the mod and return the status lines."""
    root = app.index.root
    saved: list[str] = []
    try:
        kept = save_texts(
            notifying_workspace_files(app.index, root, app.note_mod_file_written),
            app.app_config,
            root,
            sanitize_component(idea_id, fallback="new_idea"),
            TextChanges(new={tooltip_key: tooltip_text}),
            saved,
            selected=app.edit_loc_file,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        return [f"❌ Tooltip localisation: {exc}"]
    lines = [f"✅ {line}" for line in saved]
    if kept:
        lines.append(
            f"⚠ '{tooltip_key}' has another text in the mod already, which was left"
            " alone. It should end with \\n, so that the next income gets a line of"
            " its own."
        )
    return lines


def _known_variables(index) -> set[str]:
    """The names that the money file uses, and the variables of the focus trees."""
    money_file = index.md_money_system_file
    script = read_file(money_file) if money_file else ""
    return {*index.variables, *tokenize(script or "")}


def _may_write(app, state, win) -> bool:
    """Tell the user why an income can't be written, or ask when it looks wrong."""
    problems = income_problems(state)
    if problems:
        messagebox.showwarning(
            tr("income.dialog.check_fields.title", "Check the Fields"),
            "\n\n".join(problems),
            parent=win,
        )
        return False
    if not app.index.loaded or not app.index.root:
        messagebox.showwarning(
            tr("dialog.no_mod_loaded.title", "No Mod Loaded"),
            tr(
                "income.dialog.no_mod_loaded.body",
                "Load your mod first (File > Load Mod) so the tool can edit the"
                " money system files.",
            ),
            parent=win,
        )
        return False
    doubts = income_doubts(state, app.index.idea_ids, _known_variables(app.index))
    if not doubts:
        return True
    question = tr("income.dialog.add_anyway", "Add the income anyway?")
    return messagebox.askyesno(
        tr("income.dialog.check_fields.title", "Check the Fields"),
        "\n\n".join([*doubts, question]),
        parent=win,
    )


def open_additional_income_wizard(app):
    """Create or link a spirit and connect it to MD's three money system files."""
    if not app.index.is_md:
        return
    win = tk.Toplevel(app)
    win.title(tr("wizard.additional_income.title", "MD Additional Income Wizard"))
    layout = WizardLayout(
        win, tr("wizard.additional_income.header", "Additional Income Wizard")
    )
    grab_when_visible(win)
    tk.Label(
        layout.header,
        text=tr(
            "wizard.additional_income.subtitle",
            "Wires up 00_money_system.txt · money_scripted_localization.txt ·"
            " {filename}",
            filename=app.app_config.loc_target.filename("MD_money"),
        ),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
    ).pack(side="left", padx=4)

    def _lbl(parent, text, bold=False, dim=False):
        fg = theme.TEXT_DIM if dim else theme.TEXT
        font = (theme.UI_FONT, 9, "bold") if bold else (theme.UI_FONT, 9)
        tk.Label(
            parent, text=text, bg=theme.BG_PANEL, fg=fg, font=font, anchor="w"
        ).pack(fill="x", pady=(6, 1))

    def _field(parent, label, hint):
        _lbl(parent, label, dim=True)
        var = tk.StringVar()
        e = tk.Entry(
            parent,
            textvariable=var,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            insertbackground=theme.TEXT,
        )
        e.pack(fill="x", ipady=3)
        tk.Label(
            parent,
            text=hint,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
            anchor="w",
        ).pack(fill="x", pady=(1, 2))
        return var

    def _sep(parent):
        tk.Frame(parent, bg=theme.BORDER_G, height=1).pack(fill="x", pady=6)

    inner = layout.form
    inner.configure(padx=12, pady=8)
    labels = income_labels()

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
    v_idea_id = _field(inner, labels["idea_id"], "e.g. HKG_free_trade_bonus")
    v_country_tag = _field(
        inner,
        labels["country_tag"],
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
        inner, labels["variable_name"], "e.g. HKG_trade_income_gain"
    )

    # ── Formula Type ───────────────────────────────────────────────────────
    formula_var = tk.StringVar(value="fixed")
    _lbl(inner, tr("income.field.formula_type", "Formula Type:"), dim=True)
    for _val, _lbl_txt in [
        (
            "fixed",
            tr(
                "income.formula.fixed", "Fixed amount  (e.g. 0.05 = $50 million a week)"
            ),
        ),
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
            inner,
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
        justify="left",
    )
    hint_lbl.pack(fill="x", padx=4, pady=(0, 4))

    _FORMULA_HINTS = {
        "fixed": tr(
            "income.formula_hint.fixed",
            "Amount = billions of dollars a week.  e.g. 0.05",
        ),
        "gdp_pct": tr(
            "income.formula_hint.gdp_pct",
            "Amount = multiplier applied to gdp_total each week.  e.g. 0.004 (~20% of"
            " GDP/year)",
        ),
        "population": tr(
            "income.formula_hint.population",
            "Amount = multiplier applied to population_total each week.  e.g. 0.00016"
            " (~$1.60 per person)",
        ),
    }

    def _update_hint(*_):
        hint_lbl.config(text="  " + _FORMULA_HINTS.get(formula_var.get(), ""))

    formula_var.trace_add("write", _update_hint)
    _update_hint()

    v_amount = _field(
        inner,
        labels["amount"],
        tr("income.hint.amount_multiplier", "value depends on formula type above"),
    )
    v_tooltip_key = _field(
        inner,
        labels["tooltip_key"],
        tr(
            "income.hint.tooltip_key",
            "shown in spirit modifier section, e.g. HKG_trade_income_TT",
        ),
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
            "These fill the localisation and idea block. You can edit the generated"
            " file after.",
        ),
    )
    v_spirit_name = _field(
        inner,
        tr("income.field.spirit_display_name", "Spirit Display Name"),
        tr("income.hint.shown_in_game", "shown in-game, e.g. Free Trade Bonus"),
    )
    _lbl(inner, tr("income.field.spirit_description", "Spirit Description"), dim=True)
    v_spirit_desc = tk.StringVar()
    text_field(inner, v_spirit_desc).pack(fill="x")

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
        tr(
            "income.hint.tooltip_display_text",
            "Leave it empty for the usual line, e.g. $+0.050 from Free Trade Bonus",
        ),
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
            "  00_money_system.txt      "
            f" {'✅ found' if app.index.md_money_system_file else '❌ not found'}"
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
            + (
                "✅ found"
                if app.index.md_money_yml_file
                else "❌ not found (will create)"
            )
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
    _lbl(inner, tr("income.field.action", "Action:"), dim=True)
    tk.Radiobutton(
        inner,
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
    ).pack(anchor="w", padx=4)
    tk.Radiobutton(
        inner,
        text=tr("income.action.also_spirit", "Also generate spirit code snippet"),
        variable=mode_var,
        value="also_spirit",
        bg=theme.BG_PANEL,
        fg=theme.TEXT,
        selectcolor=theme.BG_CARD,
        font=(theme.UI_FONT, 9),
        activebackground=theme.BG_PANEL,
    ).pack(anchor="w", padx=4)

    preview_header(layout.preview)
    result_frm = tk.Frame(
        layout.preview,
        bg=theme.BG_DEEP,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    preview = script_preview(layout.preview)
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
        result_frm.pack(
            side="bottom", fill="x", padx=8, pady=(0, 8), before=preview.master
        )

    fields = {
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

    def _refresh_preview(*_):
        result_frm.pack_forget()
        preview.configure(state="normal")
        preview.delete("1.0", "end")
        state = with_placeholders(collect_additional_income_state(fields))
        preview.insert("1.0", _generators.build_income_output(state))
        preview.configure(state="disabled")

    for var in fields.values():
        var.trace_add("write", _refresh_preview)
    _refresh_preview()

    def _apply():
        state = collect_additional_income_state(fields)
        if not _may_write(app, state, win):
            return
        idea_id = state["idea_id"]
        tooltip_key = state["tooltip_key"]

        output_lines = []

        # ── Run the 3-file writer ─────────────────────────────────────
        saved, errs = app._apply_md_additional_income(
            idea_id,
            state["variable_name"],
            state["amount"],
            tooltip_key,
            formula_type=state["formula_type"],
        )
        output_lines.append("── Money System Files ──────────────────────")
        output_lines.extend(saved)
        if errs:
            output_lines.append("")
            output_lines.append("⚠ Warnings / manual steps:")
            output_lines.extend(errs)

        # ── Also write localisation for tooltip ──────────────────────
        output_lines.extend(
            _save_tooltip_localisation(
                app, idea_id, tooltip_key, _generators.income_tooltip(state)
            )
        )

        # ── Generate spirit code snippet ──────────────────────────────
        if state["mode"] == "also_spirit":
            output_lines.append("")
            output_lines.append(
                "── Spirit Code Snippet (paste into your ideas file) ──"
            )
            snippet = _generators.income_spirit_from_state(state)
            output_lines.append(snippet)

            win.clipboard_clear()
            win.clipboard_append(snippet)
            output_lines.append("(Spirit snippet copied to clipboard)")

        _set_result(
            "\n".join(output_lines), theme.GREEN_LIGHT if not errs else theme.ORANGE
        )

    layout.actions(
        save=_apply,
        save_hint=tr("income.apply_wire_money", "Apply - Wire Up Money System Files"),
        generate=lambda: preview.get("1.0", "end-1c"),
        close=win.destroy,
    )
