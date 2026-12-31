"""The form of the Decision Maker."""

import tkinter as tk
from collections.abc import Callable, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any

from hoi4cm.core import tr
from hoi4cm.ui import open_gfx_placement_editor, open_universal_gfx_browser, theme
from hoi4cm.ui.block_list import scroll_to_show
from hoi4cm.ui.widgets import empty_frame
from hoi4cm.wizards import _generators
from hoi4cm.wizards._fields import FieldRows, RecordFields
from hoi4cm.wizards._layout import badge
from hoi4cm.wizards.decision.records import Selection

if TYPE_CHECKING:
    from hoi4cm.wizards.decision.window import DecisionWizard

_STATE_TARGETS = (
    "yes",
    "any_owned_state",
    "any_controlled_state",
    "any",
    "europe",
    "africa",
    "north_america",
    "south_america",
    "asia",
    "oceania",
    "middle_east",
)
_MAP_MODES = ("map_only", "decision_view_only", "map_and_decisions_view")
# The fields that are on a tab of a targeted decision.
_TARGET_TABS = {
    "targets": "targets",
    "targets_dynamic": "targets",
    "target_non_existing": "targets",
    "target_array": "target_array",
    "target_trigger": "target_trigger",
}


class DecisionForm:
    """The form in the middle, which edits the selected category or decision."""

    def __init__(self, wizard: DecisionWizard) -> None:
        self.wizard = wizard
        self.app = wizard.app
        self.win = wizard.win
        self.layout = wizard.layout
        self.body = self.layout.form
        self.fields = RecordFields({}, wizard.show_edits)
        self._shown: Selection = (None, None)
        self._tab = tk.StringVar(value="targets")

    def save(self) -> None:
        """Write what the form shows to its record."""
        self.fields.save()

    def show_selected(self) -> None:
        """Show the selected record, at the same place when it was open already.

        This drops what the form shows now, so call ``save`` first to keep that.
        """
        top = self.layout.canvas.canvasy(0)
        if self._shown != self.wizard.selected:
            top = 0
            self._tab = tk.StringVar(value="targets")
        self._shown = kind, uid = self.wizard.selected
        empty_frame(self.body)
        record = self.wizard.get_record(kind, uid)
        self.fields = RecordFields(
            record or {}, self.wizard.show_edits, history=self.wizard
        )
        rows = FieldRows(self.fields, self.body)
        if record is None:
            self._build_empty()
        elif kind == "cat":
            self._build_category(rows)
        else:
            self._build_decision(rows)
        self._scroll_to(top)

    def show_field(self, keys: Sequence[str]) -> None:
        """Go to the first of these fields that is in the form."""
        for key in keys:
            if self._tab.get() != (tab := _TARGET_TABS.get(key, self._tab.get())):
                self._tab.set(tab)
        widget = self.fields.widget(keys)
        if widget is None:
            return
        widget.focus_set()
        if isinstance(widget, tk.Entry):
            widget.icursor("end")
        canvas, row = self.layout.canvas, widget.master
        canvas.update_idletasks()
        top = row.winfo_rooty() - self.body.winfo_rooty()
        bottom = top + row.winfo_height()
        view_top, view_height = canvas.canvasy(0), canvas.winfo_height()
        start = scroll_to_show(top, bottom, view_top, view_height, 1)
        if start is not None:
            self._scroll_to(start)

    def _scroll_to(self, top: float) -> None:
        """Scroll until this many pixels of the form are above the view."""
        canvas = self.layout.canvas
        if top:
            # The canvas only knows how high the new fields are after this.
            canvas.update_idletasks()
        canvas.yview_moveto(top / self.body.winfo_height())

    def _build_empty(self) -> None:
        tk.Label(
            self.body,
            text=tr(
                "decision.empty_selection",
                "\n  Select a category or decision\n  from the tree on the left.",
            ),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 10),
            justify="center",
        ).pack(pady=40)

    def _build_title(
        self, parent: tk.Frame, record_id: str, *kinds: tuple[str, str, str, str]
    ) -> None:
        """The record's kinds as badges, its ID, and the buttons for all of it."""
        tk.Label(parent, text="", bg=theme.BG_PANEL, height=1).pack()
        row = tk.Frame(parent, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=14, pady=(4, 8))
        font = (theme.UI_FONT, 9, "bold")
        for kind in kinds:
            badge(row, *kind, padx=(0, 6), pady=0, font=font, inset=(6, 2))
        for label, command, color in (
            (
                tr("common.duplicate", "Duplicate"),
                self.wizard.duplicate_selected,
                theme.TEAL,
            ),
            (tr("common.delete", "Delete"), self.wizard.delete_selected, theme.RED),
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
            ).pack(side="right", padx=(4, 0))
        # Packed last, so a long ID can't push the buttons out.
        tk.Label(
            row,
            text=record_id,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

    def _image_row(self, rows: FieldRows, label: str, key: str, **notes: str) -> None:
        """An image field that opens the browser on the decision images.

        For images with conditions it is a box with their script. One key would replace
        all of them, so there is a button for that.
        """
        record = rows.fields.record
        script = record.get(f"{key}_script", "")
        has_conditions = tk.BooleanVar(value=bool(script))

        def browse(pick: Callable[[str], None]) -> None:
            open_universal_gfx_browser(
                self.win,
                lambda gfx_key, _path: pick(gfx_key),
                title=tr("gfx.browser_for", "GFX Browser - {label}", label=label),
                gfx_hints=["decisions", "ideas"],
                index=self.app.index,
                config=self.app.app_config,
            )

        def use_one() -> None:
            """Take the image that the preview shows."""
            self.wizard.snapshot()
            record[key] = _generators.shown_image(record, key)
            record[f"{key}_script"] = ""
            has_conditions.set(False)
            self.wizard.show_edits()

        def build(part: FieldRows) -> None:
            if not has_conditions.get():
                part.image(label, key, browse, **notes)
                return
            part.script(
                tr(
                    "decision.field.with_conditions",
                    "{label}  (with conditions)",
                    label=label,
                ),
                f"{key}_script",
                lines=min(script.count("\n") + 1, 12),
            )
            self._button(
                part.parent,
                tr("decision.button.use_one_image", "Use one image instead"),
                use_one,
            )

        rows.part(build, has_conditions)

    # Categories

    def _build_category(self, rows: FieldRows) -> None:
        cat = rows.fields.record
        self.layout.heading.config(
            text=tr("decision.category_properties_header", "  CATEGORY PROPERTIES")
        )
        rows.part(self._category_title, "cat_id")

        rows.section(tr("decision.section.identity", "Identity"), theme.GOLD)
        rows.entry(
            tr("decision.field.category_id", "Category ID"),
            "cat_id",
            hint=tr(
                "decision.hint.category_id",
                "Used in decisions files:  my_category = { ... }",
            ),
        )
        rows.entry(
            tr("decision.field.display_name_loc", "Display Name (localisation)"),
            "loc_name",
            mono=False,
            hint=tr(
                "decision.hint.loc_key_colour",
                "Loc key shown in-game. Use §Y...§! for colour.",
            ),
        )
        rows.text(
            tr("decision.field.description_loc", "Description (localisation)"),
            "loc_desc",
            hint=tr(
                "decision.hint.category_tooltip",
                "Tooltip text shown when hovering the category.",
            ),
        )

        rows.section(
            tr("decision.section.gfx_icon_picture", "GFX - Icon + Picture"),
            theme.PURPLE,
        )
        self._image_row(
            rows,
            tr("common.icon", "Icon"),
            "icon",
            note=tr(
                "decision.note.category_icon_prefix",
                "Auto-prefixed → GFX_decision_category_<n>  "
                "(or use full GFX_ name directly)",
            ),
        )
        self._image_row(
            rows,
            tr(
                "decision.field.picture_category_detail",
                "Picture (category detail panel)",
            ),
            "picture",
            warning=tr(
                "decision.warn.category_picture",
                "Picture only renders if a localisation description is set above",
            ),
        )
        self._button(
            self.body,
            tr("gfx_placement.open_visual_editor", "Visual Placement Editor ->"),
            partial(self._open_placement_editor, rows.fields),
        )

        rows.section(tr("decision.section.triggers", "Triggers"), theme.TEAL)
        rows.script(
            tr(
                "decision.field.allowed_category",
                "allowed  (checked ONCE at game start)",
            ),
            "allowed",
            note=tr("decision.tag.once_only", "once-only"),
        )
        rows.script(
            tr("decision.field.visible_category", "visible  (checked every frame)"),
            "visible",
            note=tr("decision.tag.per_frame", "per-frame"),
        )

        rows.section(tr("decision.section.options", "Options"), theme.BLUE)
        rows.entry(
            tr("decision.field.priority", "Priority"),
            "priority",
            hint=tr(
                "decision.hint.category_priority",
                "Higher = closer to top.  Default = 1",
            ),
        )
        rows.toggle(
            tr(
                "decision.toggle.visible_when_empty",
                "visible_when_empty — show category even with no visible decisions",
            ),
            "visible_when_empty",
        )
        rows.toggle(
            tr(
                "decision.toggle.on_map_area",
                "on_map_area — camera move button at top of list",
            ),
            "on_map_area",
        )
        rows.entry(
            tr("decision.field.scripted_gui", "Scripted GUI"),
            "scripted_gui",
            value=_generators._strip_val(cat["scripted_gui"]),
            hint=tr(
                "decision.hint.scripted_gui",
                "Name of a scripted GUI to show inside the category",
            ),
        )
        rows.part(self._map_area_card, "on_map_area")

    def _category_title(self, rows: FieldRows) -> None:
        kind = "CATEGORY", theme.GOLD, theme.YELLOW_BG, theme.YELLOW_BD
        self._build_title(rows.parent, rows.value("cat_id"), kind)

    def _map_area_card(self, rows: FieldRows) -> None:
        if not rows.value("on_map_area"):
            return
        card = rows.card()
        tk.Label(
            card.parent,
            text=tr("decision.section.on_map_area_config", "  ON MAP AREA CONFIG"),
            bg=theme.BG_CARD,
            fg=theme.TEAL,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
        ).pack(fill="x")
        card.entry("Target state", "map_state", hint="state ID")
        card.entry("Name (loc key)", "map_name", hint="localisation key")
        card.entry("Zoom level", "map_zoom", hint="50–3000  (lower = more zoomed in)")
        card.script("target_root_trigger", "map_trigger")

    @staticmethod
    def _button(parent: tk.Misc, text: str, command: Callable[[], None]) -> None:
        row = tk.Frame(parent, bg=theme.BG_PANEL)
        row.pack(fill="x", padx=14, pady=(4, 2))
        tk.Button(
            row,
            text=text,
            command=command,
            bg=theme.YELLOW_BG,
            fg=theme.GOLD,
            relief="flat",
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            padx=10,
            pady=5,
            highlightthickness=1,
            highlightbackground=theme.YELLOW_BD,
        ).pack(side="left")

    def _open_placement_editor(self, fields: RecordFields) -> None:
        """Place the category's icon and picture on a mock-up of its panel."""
        index = self.app.index
        items = []
        for role, x, y, width, height in (
            ("icon", 8, 6, 24, 24),
            ("picture", 8, 44, 120, 90),
        ):
            key = _generators.shown_image(fields.record, role)
            if key:
                path = index.idea_sprites.get(key, index.sprites.get(key, ""))
                items.append(
                    {
                        "gfx_key": key,
                        "abs_path": path,
                        "role": role,
                        "x": x,
                        "y": y,
                        "w": width,
                        "h": height,
                    }
                )

        def confirm(placed: list[dict[str, Any]], _code: str) -> None:
            for item in placed:
                role = item["role"]
                # One key would replace all of those with conditions.
                has_conditions = fields.record.get(f"{role}_script")
                if role in ("icon", "picture") and not has_conditions:
                    fields.variable(role).set(item["gfx_key"])

        open_gfx_placement_editor(
            self.win,
            initial_items=items,
            on_confirm=confirm,
            index=index,
            config=self.app.app_config,
        )

    # Decisions

    def _build_decision(self, rows: FieldRows) -> None:
        self.layout.heading.config(
            text=tr("decision.properties_header", "  DECISION PROPERTIES")
        )
        rows.part(
            self._decision_title, "dec_id", "targeted", "is_mission", "fire_only_once"
        )
        self._identity_section(rows)
        self._trigger_section(rows)
        self._cost_section(rows)
        self._timer_section(rows)
        self._mission_section(rows)
        self._targeting_section(rows)
        self._map_section(rows)
        self._effect_section(rows)
        self._ai_section(rows)

    def _decision_title(self, rows: FieldRows) -> None:
        kinds = [("DECISION", theme.BLUE, theme.BLUE_BG, theme.BLUE_BD)]
        if rows.value("targeted") != "none":
            kinds.append(("TARGETED", theme.TEAL, theme.CYAN_BG, theme.CYAN_BD))
        if rows.value("is_mission"):
            kinds.append(("MISSION", theme.PURPLE, theme.PURPLE_BG, theme.PURPLE_BD))
        if rows.value("fire_only_once"):
            kinds.append(("ONCE", theme.ORANGE, theme.ORANGE_BG, theme.ORANGE_BD))
        self._build_title(rows.parent, rows.value("dec_id"), *kinds)

    def _identity_section(self, rows: FieldRows) -> None:
        rows.section(tr("decision.section.identity", "Identity"), theme.GOLD)
        rows.entry(
            tr("decision.field.decision_id", "Decision ID"),
            "dec_id",
            hint=tr("decision.hint.decision_id", "Unique key, e.g. TAG_my_decision"),
        )
        rows.entry(
            tr("decision.field.display_name_loc", "Display Name (localisation)"),
            "loc_name",
            mono=False,
            hint=tr(
                "decision.hint.loc_key_colour",
                "Loc key shown in-game. Use §Y...§! for colour.",
            ),
        )
        rows.text(
            tr(
                "decision.field.description_loc_optional",
                "Description (localisation, optional)",
            ),
            "loc_desc",
        )
        self._image_row(
            rows,
            tr("common.icon", "Icon"),
            "icon",
            note=tr(
                "decision.note.decision_icon_prefix",
                "Auto-prefixed → GFX_decision_<n>  (or full GFX_ name). "
                "For icons with conditions, write blocks in the Code tab:  "
                "icon = { key = GFX_... trigger = { ... } }",
            ),
        )
        rows.entry(
            tr("decision.field.chain_group", "Chain / group tag (visual only)"),
            "chain",
        )

    def _trigger_section(self, rows: FieldRows) -> None:
        rows.section(tr("decision.section.triggers", "Triggers"), theme.TEAL)
        rows.script(
            tr(
                "decision.field.allowed_decision",
                "allowed  (once-only at game start)",
            ),
            "allowed",
            note=tr("decision.tag.once_only", "once-only"),
        )
        rows.script(
            tr(
                "decision.field.visible_decision",
                "visible  (per-frame — makes decision show)",
            ),
            "visible",
            note=tr("decision.tag.per_frame", "per-frame"),
        )
        rows.script(
            tr(
                "decision.field.available_decision",
                "available  (per-frame — enables or greys out)",
            ),
            "available",
            note=tr("decision.tag.per_frame", "per-frame"),
        )

    def _cost_section(self, rows: FieldRows) -> None:
        rows.section(tr("decision.section.cost", "Cost"), theme.BLUE)
        rows.choice(
            tr("decision.toggle.custom_cost", "Use custom cost (non-PP cost)"),
            "cost_type",
            "custom",
            "pp",
            note=tr("decision.tag.visual_only", "visual only"),
        )
        rows.part(self._cost_fields, "cost_type")

    def _cost_fields(self, rows: FieldRows) -> None:
        if rows.value("cost_type") == "pp":
            rows.entry(
                tr("decision.cost_pp", "COST (POLITICAL POWER)"),
                "cost",
                hint=tr("decision.cost_hint", "Can be a variable.  Default = 0"),
            )
            return
        card = rows.card()
        card.script("custom_cost_trigger", "custom_cost_trigger")
        card.entry(
            tr("decision.field.custom_cost_text", "custom_cost_text (loc key)"),
            "custom_cost_text",
        )
        card.entry(
            "ai_hint_pp_cost",
            "ai_hint_pp_cost",
            hint=tr(
                "decision.hint.ai_hint_pp_cost",
                "Tell AI how much PP to save (optional)",
            ),
        )
        card.banner(
            tr(
                "decision.warn.custom_cost",
                "⚠ Custom cost does NOT deduct anything automatically —\n"
                "add hidden_effect in complete_effect to subtract manually",
            )
        )

    def _timer_section(self, rows: FieldRows) -> None:
        rows.section(tr("decision.section.timer", "Timer"), theme.PURPLE)
        rows.entry(
            tr(
                "decision.field.days_remove",
                "days_remove  (-1 = never auto-removes, blank = no timer)",
            ),
            "days_remove",
        )
        rows.entry(
            tr(
                "decision.field.days_re_enable",
                "days_re_enable  (cooldown, blank = next day)",
            ),
            "days_re_enable",
        )
        rows.toggle(
            tr(
                "decision.toggle.fire_only_once",
                "fire_only_once — disappears after first use",
            ),
            "fire_only_once",
        )
        rows.toggle(
            tr(
                "decision.toggle.fixed_random_seed",
                "fixed_random_seed — same random result each use (default ON)",
            ),
            "fixed_random_seed",
        )

    def _mission_section(self, rows: FieldRows) -> None:
        rows.section(tr("decision.section.mission_mode", "Mission Mode"), theme.PURPLE)
        rows.toggle(
            tr(
                "decision.toggle.mission_mode",
                "Turn into a MISSION (adds days_mission_timeout)",
            ),
            "is_mission",
        )
        rows.part(self._mission_card, "is_mission")

    def _mission_card(self, rows: FieldRows) -> None:
        if not rows.value("is_mission"):
            return
        card = rows.card()
        card.entry("days_mission_timeout", "mission_timeout")
        card.toggle(
            tr(
                "decision.toggle.selectable_mission",
                "selectable_mission - player must click to activate",
            ),
            "selectable_mission",
        )
        card.toggle(
            tr(
                "decision.toggle.is_good",
                "is_good - swaps tooltip to show 'Effects when failed'",
            ),
            "is_good",
        )
        card.script(
            tr(
                "decision.field.activation",
                "ACTIVATION  (REPLACES VISIBLE - CHECKED DAILY)",
            ),
            "activation",
        )
        card.banner(
            tr(
                "decision.warn.mission_visible",
                "⚠ visible = {} does NOTHING in missions — use activation instead",
            )
        )
        card.script(
            tr(
                "decision.field.timeout_effect",
                "TIMEOUT_EFFECT  (FIRES IF TIMER RUNS OUT)",
            ),
            "timeout_effect",
            picker="effect",
        )

    def _targeting_section(self, rows: FieldRows) -> None:
        rows.section(tr("decision.section.targeting", "Targeting"), theme.TEAL)
        # Both boxes set the same field, so ticking one clears the other.
        rows.choice(
            tr(
                "decision.targeted_country", "Targeted decision (FROM = target country)"
            ),
            "targeted",
            "country",
            "none",
        )
        rows.choice(
            tr("decision.targeted_state", "State targeted (FROM = target state)"),
            "targeted",
            "state",
            "none",
        )
        # A new variable, because the old one would build the old rows again.
        self._tab = tab = tk.StringVar(value=self._tab.get())

        def build(rows: FieldRows) -> None:
            if rows.value("targeted") == "none":
                self._war_warnings(rows.card())
            else:
                self._target_card(rows.card(), tab)

        rows.part(build, "targeted", tab)

    def _war_warnings(self, card: FieldRows) -> None:
        for flag, tag, name in (
            ("war_target_complete", "war_complete_tag", "war_with_on_complete"),
            ("war_target_remove", "war_remove_tag", "war_with_on_remove"),
        ):
            wanted = bool(card.fields.record[tag])
            card.toggle(f"{name} = TAG", flag, value=wanted)
            card.part(partial(self._war_tag, flag, tag), flag)

    @staticmethod
    def _war_tag(flag: str, tag: str, rows: FieldRows) -> None:
        if rows.value(flag):
            rows.entry(tr("decision.field.target_tag", "TARGET TAG"), tag)
        elif rows.fields.record[tag]:
            rows.fields.variable(tag).set("")

    def _target_card(self, card: FieldRows, tab: tk.StringVar) -> None:
        self._target_tabs(card, tab)
        if tab.get() == "targets":
            card.entry("TARGETS = { TAG TAG TAG ... }", "targets")
            card.toggle(
                tr(
                    "decision.toggle.targets_dynamic",
                    "targets_dynamic — include civil war / dynamic countries",
                ),
                "targets_dynamic",
            )
            card.toggle(
                tr(
                    "decision.toggle.target_non_existing",
                    "target_non_existing — allow non-existing countries",
                ),
                "target_non_existing",
            )
        elif tab.get() == "target_array":
            card.entry(
                tr("decision.field.target_array", "TARGET_ARRAY (GAME ARRAY NAME)"),
                "target_array",
                hint=tr(
                    "decision.hint.target_array",
                    "e.g. enemies, allies, controlled_states",
                ),
            )
        else:
            card.script(
                tr(
                    "decision.field.target_trigger",
                    "TARGET_TRIGGER  (ROOT = DECIDER, FROM = TARGET)",
                ),
                "target_trigger",
                lines=3,
            )
        card.script(
            tr(
                "decision.field.target_root_trigger",
                "TARGET_ROOT_TRIGGER  "
                "(ROOT ONLY — RUNS BEFORE TARGET_TRIGGER FOR PERFORMANCE)",
            ),
            "target_root_trigger",
        )
        if card.value("targeted") == "state":
            card.options(
                tr("decision.field.state_target_scope", "STATE_TARGET SCOPE"),
                "state_target_scope",
                _STATE_TARGETS,
                hint=(
                    "any / any_owned_state / any_controlled_state / europe / africa ..."
                ),
            )
            card.options("ON_MAP_MODE", "on_map_mode", _MAP_MODES)
        tk.Label(
            card.parent,
            text=tr("decision.field.war_warnings_targeted", "WAR WARNINGS (TARGETED)"),
            bg=theme.BG_CARD,
            fg=theme.RED,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
            padx=6,
        ).pack(fill="x", pady=(8, 2))
        card.toggle(
            tr(
                "decision.toggle.war_with_target_on_complete",
                "war_with_target_on_complete — warn FROM on complete",
            ),
            "war_target_complete",
        )
        card.toggle(
            tr(
                "decision.toggle.war_with_target_on_remove",
                "war_with_target_on_remove — warn FROM on remove",
            ),
            "war_target_remove",
        )

    def _target_tabs(self, card: FieldRows, tab: tk.StringVar) -> None:
        """The ways to name the targets, of which one shows at a time."""
        row = tk.Frame(card.parent, bg=theme.BG_CARD)
        row.pack(fill="x", padx=6, pady=(2, 6))
        for name, label in (
            ("targets", "targets = {}"),
            ("target_array", "target_array"),
            ("target_trigger", "target_trigger"),
        ):
            active = tab.get() == name
            tk.Button(
                row,
                text=label,
                command=partial(tab.set, name),
                bg=theme.BLUE_BG if active else theme.BG_CARD,
                fg=theme.BLUE if active else theme.TEXT_DIM,
                relief="flat",
                font=(theme.UI_FONT, 9),
                cursor="hand2",
                padx=8,
                pady=3,
                highlightthickness=1,
                highlightbackground=theme.BLUE_BD if active else theme.BORDER_G,
            ).pack(side="left", padx=(0, 4))

    def _map_section(self, rows: FieldRows) -> None:
        rows.section(
            tr("decision.section.highlight_map", "Highlight States & Map Mode"),
            theme.TEAL,
        )
        tk.Label(
            self.body,
            text=tr(
                "decision.hint.highlight_map",
                "  Paste raw highlight_states block. For non-targeted decisions that"
                " show on map, also set on_map_mode.",
            ),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
            wraplength=380,
        ).pack(fill="x", padx=14)
        rows.script(
            tr(
                "decision.field.highlight_states",
                "highlight_states  (optional - highlights states on map)",
            ),
            "highlight_states",
            lines=3,
        )
        rows.entry(
            tr(
                "decision.field.on_map_mode",
                "on_map_mode  (non-targeted, e.g. map_and_decisions_view - leave blank"
                " to omit)",
            ),
            "on_map_mode",
        )

    def _effect_section(self, rows: FieldRows) -> None:
        rows.section(tr("decision.section.effects", "Effects"), theme.GREEN)
        rows.script(
            tr(
                "decision.field.complete_effect",
                "complete_effect  (fires immediately on selection)",
            ),
            "complete_effect",
            lines=4,
            picker="effect",
        )
        rows.part(self._timer_effects, "days_remove")

    def _timer_effects(self, rows: FieldRows) -> None:
        if not rows.value("days_remove").strip():
            return
        rows.script(
            tr(
                "decision.field.remove_effect", "remove_effect  (fires when timer ends)"
            ),
            "remove_effect",
            lines=3,
            picker="effect",
        )
        rows.script(
            tr(
                "decision.field.cancel_effect",
                "cancel_effect  (fires on early cancel, no remove_effect)",
            ),
            "cancel_effect",
            picker="effect",
        )
        rows.script(
            tr(
                "decision.field.cancel_trigger",
                "cancel_trigger  (cancels timer without remove_effect)",
            ),
            "cancel_trigger",
        )
        rows.toggle(
            tr(
                "decision.toggle.cancel_if_not_visible",
                "cancel_if_not_visible - auto-cancel when not visible",
            ),
            "cancel_if_not_visible",
        )
        rows.script(
            tr("decision.field.modifier", "modifier  (active during timer)"),
            "modifier",
            picker="modifier",
        )
        rows.script(
            tr(
                "decision.field.remove_trigger",
                "remove_trigger  (instantly fires remove_effect)",
            ),
            "remove_trigger",
        )

    def _ai_section(self, rows: FieldRows) -> None:
        rows.section(tr("decision.section.ai", "AI"), theme.ORANGE)
        rows.banner(
            tr(
                "decision.warning.ai_will_do_required",
                "AI will NEVER take this decision by default - ai_will_do is required",
            ),
            danger=True,
        )
        rows.script(
            tr(
                "decision.field.ai_will_do",
                "ai_will_do  (MTTH block - base + modifier triggers)",
            ),
            "ai_will_do",
            lines=3,
        )
        rows.entry(
            tr("decision.field.priority_raw", "priority"),
            "priority",
            hint=tr(
                "decision.hint.ai_priority", "Higher = shown earlier in AI evaluation"
            ),
        )
