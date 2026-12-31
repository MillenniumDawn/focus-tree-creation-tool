"""The tabs on the right of the Decision Maker, and the in-game preview."""

import tkinter as tk
from functools import partial
from typing import TYPE_CHECKING, Any

from hoi4cm.core import tr
from hoi4cm.ui import theme
from hoi4cm.ui.block_list import Block, VirtualBlockList
from hoi4cm.ui.widgets import empty_frame
from hoi4cm.wizards._generators import shown_image
from hoi4cm.wizards._layout import bind_click
from hoi4cm.wizards.decision.chain_view import chain_view_blocks
from hoi4cm.wizards.decision.images import DecisionImages, ImageLabel
from hoi4cm.wizards.decision.loc_text import display_text, loc_runs, loc_text_height
from hoi4cm.wizards.decision.records import decision_pp_cost

if TYPE_CHECKING:
    from hoi4cm.wizards.decision.window import DecisionWizard

# The colors of the game's § codes.
TEXT_COLORS = {
    "Y": theme.GAME_CODE_Y,  # gold
    "R": theme.GAME_CODE_R,  # red
    "G": theme.GAME_CODE_G,  # green
    "B": theme.GAME_CODE_B,  # blue
    "W": theme.GAME_CODE_W,  # white/near-white
    "b": theme.GAME_CODE_LB,  # light blue
    "g": theme.GAME_CODE_LG,  # light green
    "T": theme.GAME_CODE_T,  # teal/purple
    "H": theme.GAME_CODE_H,  # orange
    "L": theme.GAME_CODE_L,  # grey
}

# Shown for a decision without an icon, by its chain.
_CHAIN_EMOJI = {"hacking": "💻", "drugs": "🧪", "currency": "💵"}


def _decision_icon_key(dec: dict[str, Any]) -> str:
    key = shown_image(dec, "icon")
    return key if not key or key.startswith("GFX_") else "GFX_decision_" + key


def _decision_name(dec: dict[str, Any]) -> str:
    prefix = "↗ " if dec["targeted"] != "none" else ""
    return prefix + (dec["loc_name"] or dec["dec_id"])


def _category_text(cat: dict[str, Any]) -> tuple[str, str, str]:
    """Name, picture key and description of a category's preview header."""
    name = cat["loc_name"] or cat["cat_id"]
    return name, shown_image(cat, "picture"), cat["loc_desc"].strip()


class DecisionPreview:
    """The tabs on the right: preview, chain view and code."""

    def __init__(self, wizard: DecisionWizard) -> None:
        self.wizard = wizard
        self.app = wizard.app
        self.win = wizard.win
        self.images = DecisionImages(self.app, self.win)
        self._tab_buttons: dict[str, tk.Button] = {}
        self._build_tabs(wizard.layout.preview)
        self.body = tk.Frame(wizard.layout.preview, bg=theme.BG_DARK)
        self._open_tab("preview")

    def _build_tabs(self, parent: tk.Frame) -> None:
        bar = tk.Frame(parent, bg=theme.BG_PANEL)
        bar.pack(fill="x")
        for tab, label in (
            ("preview", tr("decision.tab.preview", "Preview")),
            ("chain", tr("decision.tab.chain_view", "Chain View")),
            ("code", tr("tab.code", "Code")),
        ):
            button = tk.Button(
                bar,
                text=label,
                command=partial(self._open_tab, tab),
                relief="flat",
                font=(theme.UI_FONT, 10),
                cursor="hand2",
                padx=14,
                pady=8,
                bd=0,
            )
            button.pack(side="left")
            self._tab_buttons[tab] = button
        tk.Button(
            bar,
            text=tr("common.refresh", "Refresh"),
            command=self.rebuild,
            bg=theme.BG_CARD,
            fg=theme.TEAL,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=8,
            pady=2,
            highlightthickness=1,
            highlightbackground=theme.TEAL,
        ).pack(side="right", padx=(0, 6), pady=4)
        tk.Label(
            bar,
            text=tr(
                "decision.preview.approximate_hint", "approximate in-game appearance"
            ),
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
        ).pack(side="right", padx=10)

    def _open_tab(self, tab: str) -> None:
        code = self.wizard.code
        if not code.leave():
            return
        self._tab = tab
        for name, button in self._tab_buttons.items():
            button.config(
                fg=theme.TEXT if name == tab else theme.TEXT_DIM,
                bg=theme.BG_DARK if name == tab else theme.BG_PANEL,
            )
        empty_frame(self.body)
        self.body.pack_forget()
        code.frame.pack_forget()
        shown = code.frame if tab == "code" else self.body
        shown.pack(fill="both", expand=True)
        if tab != "code":
            self._rows = VirtualBlockList(self.body, padx=10)
            self._rows.pack(fill="both", expand=True)
        self.rebuild()
        self.see(self.wizard.selected[1])

    def see(self, uid: str | None) -> None:
        """Scroll to a record in the open tab. The code stays where it is."""
        if self._tab != "code":
            self._rows.see(uid)

    def rebuild(self) -> None:
        """Show the records as they are now in the open tab, at the same scroll."""
        self.wizard.form.save()
        if self._tab == "code":
            self.wizard.code.refresh()
        elif self._tab == "chain":
            decs = (
                dec
                for cat in self.wizard.cats
                for dec in self.wizard.decs_for(cat["uid"])
            )
            self._rows.set_blocks(chain_view_blocks(decs), bottom_padding=14)
        else:
            self._rows.set_blocks(self._preview_blocks(), bottom_padding=8)

    def _preview_blocks(self) -> list[Block]:
        """For each visible category a header, then a row for each decision."""
        blocks: list[Block] = []
        for cat in self.wizard.cats:
            if self.wizard.cat_visible.get(cat["uid"], True):
                decs = self.wizard.decs_for(cat["uid"])
                gap = 16 if blocks else 8
                blocks.append(self._header_block(cat, gap, last=not decs))
                for i, dec in enumerate(decs):
                    blocks.append(self._row_block(dec, i, last=i == len(decs) - 1))
        return blocks

    def _header_block(self, cat: dict[str, Any], gap: int, *, last: bool) -> Block:
        name, picture, description = _category_text(cat)
        size = (
            "header",
            loc_text_height(name, 320),
            bool(picture),
            loc_text_height(description, 300) if description else 0,
            last,
        )
        return Block(
            lambda parent: self._header(parent, cat, last), size, gap, cat["uid"]
        )

    def _row_block(self, dec: dict[str, Any], i: int, *, last: bool) -> Block:
        size = "row", loc_text_height(_decision_name(dec), 240), last
        return Block(
            lambda parent: self._row(parent, dec, i, last), size, key=dec["uid"]
        )

    def _header(self, parent: tk.Misc, cat: dict[str, Any], last: bool) -> tk.Widget:
        border, panel = _panel(parent, first=True, last=last)
        name, picture, description = _category_text(cat)
        header = tk.Frame(panel, bg=theme.GAME_HEADER_BG)
        header.pack(fill="x")
        icon_key = shown_image(cat, "icon")
        icon = self.images.icon(icon_key, 32)
        if icon:
            icon_box: tk.Widget = ImageLabel(
                header, icon, bg=theme.GAME_HEADER_BG, width=32, height=32, bd=0
            )
        else:
            icon_box = tk.Frame(header, bg=theme.GAME_TILE, width=32, height=32)
        icon_box.pack(side="left", padx=8, pady=6)
        self._bind_copy_menu(icon_box, icon_key)
        self._loc_text(
            header, name, theme.GAME_TEXT, ("Palatino Linotype", 12, "bold"), 320
        )
        tk.Frame(panel, bg=theme.GAME_TILE, height=1).pack(fill="x")

        if picture or description:
            row = tk.Frame(panel, bg=theme.GAME_PANEL_BG)
            row.pack(fill="x", padx=10, pady=8)
            if picture:
                image = self.images.picture(picture, 64)
                _tile(row, 64, image, "🎖", 24).pack(side="left", padx=(0, 10))
            if description:
                self._loc_text(
                    row, description, theme.GAME_TEXT_DIM, ("Palatino Linotype", 9), 300
                )
        tk.Frame(panel, bg=theme.GAME_TILE, height=1).pack(fill="x")
        return border

    def _row(
        self, parent: tk.Misc, dec: dict[str, Any], i: int, last: bool
    ) -> tk.Widget:
        border, panel = _panel(parent, last=last)
        bg = theme.GAME_ROW_A if i % 2 == 0 else theme.GAME_ROW_B
        row = tk.Frame(panel, bg=bg, cursor="hand2")
        row.pack(fill="x")
        icon_key = _decision_icon_key(dec)
        emoji = _CHAIN_EMOJI.get(dec["chain"].lower(), "⚖")
        icon = _tile(row, 26, self.images.icon(icon_key, 24), emoji, 9)
        icon.pack(side="left", padx=(10, 6), pady=4)
        self._bind_copy_menu(icon, icon_key)
        name = self._loc_text(
            row, _decision_name(dec), theme.GAME_TEXT, ("Palatino Linotype", 10), 240
        )
        name.config(cursor="hand2")
        cost = decision_pp_cost(dec)
        if cost:
            tk.Label(row, text="🏛", bg=bg, font=(theme.UI_FONT, 9)).pack(
                side="left", padx=(0, 1)
            )
            tk.Label(
                row,
                text=cost,
                bg=bg,
                fg=theme.GAME_CODE_Y,
                font=(theme.UI_FONT, 9),
            ).pack(side="left", padx=(0, 6))
        tk.Frame(row, bg=theme.GREEN, width=12, height=12).pack(
            side="right", padx=(2, 8), pady=8
        )

        def open_in_form(_event: tk.Event) -> str:
            self.wizard.open_record("dec", dec["uid"])
            return "break"  # or the text of the name takes the focus

        bind_click(row, open_in_form)
        if not last:
            tk.Frame(panel, bg=theme.GAME_DIVIDER, height=1).pack(fill="x")
        return border

    def _loc_text(
        self,
        parent: tk.Frame,
        text: str,
        color: str,
        font: tuple[Any, ...],
        wraplength: int,
    ) -> tk.Text:
        """A read-only localisation text, with its color codes and tokens shown."""
        widget = tk.Text(
            parent,
            bg=parent["bg"],
            fg=color,
            font=font,
            relief="flat",
            bd=0,
            highlightthickness=0,
            wrap="word",
            width=int(wraplength / 7),  # approx chars per line
            height=loc_text_height(text, wraplength),
            cursor="arrow",
            exportselection=False,
            spacing1=1,
            spacing2=1,
            spacing3=1,
        )
        widget.pack(side="left", fill="x", expand=True, padx=(0, 4))
        italic = (font[0], font[1], "italic")
        widget.tag_config("base", foreground=color)
        for code, code_color in TEXT_COLORS.items():
            widget.tag_config(f"clr_{code}", foreground=code_color)
        widget.tag_config("scrloc", foreground=theme.GAME_SCRIPTED_LOC, font=italic)
        widget.tag_config("var", foreground=theme.PURPLE, font=italic)
        names = self.app.app_config.country_tag_names
        for run, style in loc_runs(display_text(text), TEXT_COLORS, names):
            widget.insert("end", run, (style,))
        widget.config(state="disabled")
        return widget

    def _bind_copy_menu(self, widget: tk.Widget, gfx_key: str) -> None:
        """Offer to copy the GFX key on a right click."""
        if not gfx_key:
            return

        def copy() -> None:
            self.win.clipboard_clear()
            self.win.clipboard_append(gfx_key)

        def show(event: tk.Event) -> None:
            menu = tk.Menu(
                self.win,
                tearoff=0,
                bg=theme.BG_CARD,
                fg=theme.TEXT,
                activebackground=theme.BLUE,
                font=(theme.UI_FONT, 9),
            )
            label = tr(
                "decision.menu.copy_gfx_key", "Copy GFX key: {gfx_key}", gfx_key=gfx_key
            )
            menu.add_command(label=label, command=copy)
            menu.post(event.x_root, event.y_root)

        for target in (widget, *widget.winfo_children()):
            target.bind("<Button-3>", show)


def _panel(
    parent: tk.Misc, *, first: bool = False, last: bool = False
) -> tuple[tk.Frame, tk.Frame]:
    """A slice of the category panel; slices stack into one bordered box."""
    border = tk.Frame(parent, bg=theme.GAME_TILE_BORDER)
    panel = tk.Frame(border, bg=theme.GAME_PANEL_BG)
    panel.pack(fill="both", expand=True, padx=1, pady=(int(first), int(last)))
    return border, panel


def _tile(
    parent: tk.Misc, size: int, image: Any, otherwise: str, font_size: int
) -> tk.Frame:
    """A square with an image, or an emoji when there is none."""
    tile = tk.Frame(
        parent,
        bg=theme.GAME_TILE,
        highlightthickness=1,
        highlightbackground=theme.GAME_TILE_BORDER,
        width=size,
        height=size,
    )
    tile.pack_propagate(False)
    if image:
        content: tk.Label = ImageLabel(tile, image, bg=theme.GAME_TILE)
    else:
        font = (theme.UI_FONT, font_size)
        content = tk.Label(tile, text=otherwise, bg=theme.GAME_TILE, font=font)
    content.pack(expand=True)
    return tile
