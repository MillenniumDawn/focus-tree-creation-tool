"""The Chain View tab of the Decision Maker: decisions grouped by chain tag."""

import tkinter as tk
from collections.abc import Iterable
from typing import Any

from hoi4cm.core import tr
from hoi4cm.ui import theme
from hoi4cm.ui.block_list import Block
from hoi4cm.wizards._layout import badge
from hoi4cm.wizards.decision.records import decision_pp_cost


def chain_view_blocks(decs: Iterable[dict[str, Any]]) -> list[Block]:
    """A header for each chain, each followed by a card for each of its decisions."""
    chains: dict[str, list[dict[str, Any]]] = {}
    for dec in decs:
        chains.setdefault(dec["chain"].strip() or "misc", []).append(dec)

    known_colors = {
        "hacking": theme.BLUE,
        "drugs": theme.ORANGE,
        "currency": theme.GOLD,
        "misc": theme.TEXT_DIM,
    }
    other_colors = (
        theme.BLUE,
        theme.TEAL,
        theme.ORANGE,
        theme.PURPLE,
        theme.GREEN,
    )
    blocks = [Block(_intro, "intro")]
    for i, (chain, members) in enumerate(chains.items()):
        color = known_colors.get(chain, other_colors[i % len(other_colors)])
        blocks.append(_header_block(chain, len(members), color))
        blocks.extend(_card_block(dec, color) for dec in members)
    blocks.append(Block(_assignment_hint, "assignment", gap_before=14))
    return blocks


def _header_block(chain: str, count: int, color: str) -> Block:
    def build(parent: tk.Misc) -> tk.Widget:
        return tk.Label(
            parent,
            text=tr(
                "decision.chain.header",
                "  ── {chain} CHAIN  ({count} decisions)",
                chain=chain.upper(),
                count=count,
            ),
            bg=theme.BG_DARK,
            fg=color,
            font=(theme.UI_FONT, 9, "bold"),
            anchor="w",
            pady=3,
        )

    return Block(build, "header", gap_before=10)


def _card_block(dec: dict[str, Any], color: str) -> Block:
    name = dec["loc_name"] or dec["dec_id"]
    return Block(
        lambda parent: _card(parent, dec, name, color),
        ("card", name.count("\n")),
        gap_before=2,
        key=dec["uid"],
    )


def _intro(parent: tk.Misc) -> tk.Widget:
    return tk.Label(
        parent,
        text=tr(
            "decision.chain.description",
            "  Decision chains - decisions sharing a chain tag are visualised as a"
            " group",
        ),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "italic"),
        pady=8,
    )


def _card(parent: tk.Misc, dec: dict[str, Any], name: str, color: str) -> tk.Widget:
    row = tk.Frame(parent, bg=theme.BG_DARK)
    card = tk.Frame(
        row, bg=theme.BG_CARD, highlightthickness=1, highlightbackground=color
    )
    card.pack(fill="x", padx=(26, 6), pady=1)
    tk.Label(
        card,
        text=name,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 10),
        anchor="w",
        padx=10,
        pady=5,
    ).pack(fill="x")
    tags = tk.Frame(card, bg=theme.BG_CARD)
    tags.pack(fill="x", padx=10, pady=(0, 5))
    if dec["targeted"] != "none":
        badge(tags, "targeted", theme.TEAL, theme.CYAN_BG, theme.CYAN_BD)
    else:
        badge(tags, "standard", theme.TEXT_DIM, theme.BG_CARD, theme.BORDER_G)
    cost = decision_pp_cost(dec)
    if cost:
        badge(tags, f"PP {cost}", theme.GOLD, theme.YELLOW_BG, theme.YELLOW_BD)
    badge(tags, dec["dec_id"], theme.TEXT_DIM, theme.BG_DARK, theme.BORDER_G)
    return row


def _assignment_hint(parent: tk.Misc) -> tk.Widget:
    box = tk.Frame(
        parent,
        bg=theme.BG_CARD,
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    tk.Label(
        box,
        text=tr("decision.chain.assignment", "  CHAIN ASSIGNMENT"),
        bg=theme.BG_CARD,
        fg=theme.GOLD,
        font=(theme.UI_FONT, 9, "bold"),
        pady=4,
    ).pack(anchor="w")
    tk.Label(
        box,
        text=tr(
            "decision.chain.assignment_hint",
            "  Set a decision's chain in its form. Chains only group decisions in"
            " this view. They are not written to the mod.",
        ),
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
        wraplength=360,
        justify="left",
    ).pack(fill="x", padx=6, pady=(0, 8))
    return box
