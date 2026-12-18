"""Color themes, grid sizes and the focus icon list.

Every themed color is a role on this module, such as ``theme.TEXT``. Read it
at the moment a widget is built or drawn. ``apply_theme`` rebinds the roles in
place, so the next build or redraw picks up the new palette, and returns the
old-to-new color map that ``hoi4cm.ui.theming`` uses to recolor live widgets.

Never ``from hoi4cm.ui.theme import TEXT``: that copies the current value and
goes stale after a switch.

Each theme gives every role its own color. The recolor pass maps colors back to
roles by value, so a shared value would recolor the wrong widgets.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

DEFAULT_THEME = "dark_professional"

# One UI family and one code family. Fonts do not change with the theme.
UI_FONT = os.environ.get("HOI4CM_UI_FONT") or {
    "win32": "Segoe UI",
    "darwin": "Helvetica Neue",
}.get(sys.platform, "DejaVu Sans")
MONO_FONT = os.environ.get("HOI4CM_MONO_FONT") or {
    "win32": "Consolas",
    "darwin": "Menlo",
}.get(sys.platform, "DejaVu Sans Mono")

# ── Roles (Dark Professional values) ─────────────────────────────────
# Neutrals, darkest first
BG_DEEP = "#080b10"  # menu bar, status bar, tool rows
BG_DARK = "#0d1117"  # window and chrome background
HEADER_BG = "#0d1525"  # dialog headers
CANVAS_BG = "#111827"  # focus-tree canvas
BG_PANEL = "#161b27"  # side panels and forms
FC_BG = "#1a2035"  # focus card body
BG_HOVER = "#1a2030"  # hover and pressed rows
BG_CARD = "#1e2435"  # inputs and cards
GRID_MINOR = "#1e293b"  # canvas cell lines
GRID_MAJOR = "#2d3a4e"  # canvas lines every other cell
BORDER = "#2d3748"  # subtle border
BORDER_G = "#374151"  # stronger border
TEXT_FAINT = "#3d5068"  # hints and shortcut labels
TEXT_DIM = "#6b7280"  # labels
TEXT_MUTED = "#94a3b8"  # secondary text
TEXT_SOFT = "#c9d1d9"  # body text in dense lists
TEXT = "#e2e8f0"  # primary text
GOLD_LT = "#f9fafb"  # brightest text
ON_ACCENT = "#0a0a0a"  # text on bright accent buttons
# Project sidebar
SIDEBAR_BG = "#102130"
SIDEBAR_ACTIVE = "#084d87"
SIDEBAR_MUTED = "#99b9d8"
SIDEBAR_DIVIDER = "#294257"
# Selection
SEL_BG = "#1d4ed8"  # strong selection
FC_SEL = "#1e3a6e"  # selected card or row
# Accents and their tints
BLUE = "#3b82f6"  # primary accent, focus ring, prerequisite arrows
BLUE_LIGHT = "#60a5fa"
BLUE_PALE = "#93c5fd"
BLUE_BG = "#152038"
BLUE_BD = "#1e3252"
RED = "#ef4444"  # errors and delete
RED_LIGHT = "#f87171"
RED_BG = "#450a0a"
RED_BD = "#3d1c1e"
RED_DEEP = "#7f1d1d"
GREEN = "#22c55e"  # success and save
GREEN_LIGHT = "#4ade80"
GREEN_PALE = "#a8d8a8"
GREEN_BG = "#14532d"
GREEN_BG_DIM = "#1a3322"
GREEN_DIM = "#4b7a5e"
ORANGE = "#f97316"  # mutually exclusive links
ORANGE_LIGHT = "#fb923c"
ORANGE_BG = "#2d1e10"
ORANGE_BD = "#503818"
AMBER = "#f59e0b"  # warnings
YELLOW = "#fbbf24"  # tree name, highlights
YELLOW_LIGHT = "#fcd34d"
YELLOW_BG = "#2a2415"
YELLOW_BD = "#3d3420"
GOLD = "#f0c040"  # cost text
CYAN = "#06b6d4"
CYAN_BG = "#142b29"
CYAN_BD = "#1d4240"
TEAL = "#2dd4bf"
PURPLE = "#a78bfa"
PURPLE_LIGHT = "#c084fc"
PURPLE_DEEP = "#a855f7"
INDIGO = "#818cf8"
PURPLE_BG = "#251e38"
PURPLE_BD = "#342d50"
# Canvas coordinate ruler
RULER_BG = "#0a0e08"
RULER_A = "#6a9a4a"
RULER_B = "#4a6a2a"
RULER_ORIGIN = "#4aaa4a"
# Script syntax highlighting
SYN_KEYWORD = "#569cd6"
SYN_VALUE = "#4ec9b0"
SYN_NUMBER = "#b5cea8"
SYN_COMMENT = "#6a9955"
SYN_STRING = "#ce9178"
SYN_GFX = "#dcdcaa"
SYN_SCOPE = "#c586c0"

ROLES = (
    "BG_DEEP",
    "BG_DARK",
    "HEADER_BG",
    "CANVAS_BG",
    "BG_PANEL",
    "FC_BG",
    "BG_HOVER",
    "BG_CARD",
    "GRID_MINOR",
    "GRID_MAJOR",
    "BORDER",
    "BORDER_G",
    "TEXT_FAINT",
    "TEXT_DIM",
    "TEXT_MUTED",
    "TEXT_SOFT",
    "TEXT",
    "GOLD_LT",
    "ON_ACCENT",
    "SIDEBAR_BG",
    "SIDEBAR_ACTIVE",
    "SIDEBAR_MUTED",
    "SIDEBAR_DIVIDER",
    "SEL_BG",
    "FC_SEL",
    "BLUE",
    "BLUE_LIGHT",
    "BLUE_PALE",
    "BLUE_BG",
    "BLUE_BD",
    "RED",
    "RED_LIGHT",
    "RED_BG",
    "RED_BD",
    "RED_DEEP",
    "GREEN",
    "GREEN_LIGHT",
    "GREEN_PALE",
    "GREEN_BG",
    "GREEN_BG_DIM",
    "GREEN_DIM",
    "ORANGE",
    "ORANGE_LIGHT",
    "ORANGE_BG",
    "ORANGE_BD",
    "AMBER",
    "YELLOW",
    "YELLOW_LIGHT",
    "YELLOW_BG",
    "YELLOW_BD",
    "GOLD",
    "CYAN",
    "CYAN_BG",
    "CYAN_BD",
    "TEAL",
    "PURPLE",
    "PURPLE_LIGHT",
    "PURPLE_DEEP",
    "INDIGO",
    "PURPLE_BG",
    "PURPLE_BD",
    "RULER_BG",
    "RULER_A",
    "RULER_B",
    "RULER_ORIGIN",
    "SYN_KEYWORD",
    "SYN_VALUE",
    "SYN_NUMBER",
    "SYN_COMMENT",
    "SYN_STRING",
    "SYN_GFX",
    "SYN_SCOPE",
)

# Older names kept for the call sites that use them. Each follows its role.
GOLD_DIM = TEXT_DIM
FC_BORDER = BORDER_G
FC_SEL_BD = BLUE
PREREQ_COL = BLUE
MUTEX_COL = ORANGE
ALIASES = {
    "GOLD_DIM": "TEXT_DIM",
    "FC_BORDER": "BORDER_G",
    "FC_SEL_BD": "BLUE",
    "PREREQ_COL": "BLUE",
    "MUTEX_COL": "ORANGE",
}

# ── Colors that never follow the theme ───────────────────────────────
SHADOW = "#000000"
# Windows draws this color transparent behind the focus Spotlight.
TRANSPARENT_KEY = "#010203"
# The event and decision previews copy HOI4's own interface.
GAME_EVENT_WIN_BG = "#0f1520"
GAME_EVENT_PIC_BG = "#090d12"
GAME_EVENT_BORDER = "#2a3d2a"
GAME_EVENT_DIVIDER = "#1a2a3a"
GAME_EVENT_INNER = "#0c1018"
GAME_EVENT_BADGE = "#3a6b3a"
GAME_EVENT_BODY_BG = "#131c2b"
GAME_EVENT_OPT_BG = "#0f1a2a"
GAME_EVENT_OPT_BORDER = "#2a3a4a"
GAME_EVENT_OPT_TEXT = "#e0e8f0"
GAME_TEXT = "#c8d4e0"
GAME_TEXT_DIM = "#8a9ab0"
GAME_PANEL_BG = "#1a1f2e"
GAME_HEADER_BG = "#141929"
GAME_TILE = "#2a3550"
GAME_TILE_BORDER = "#3a4a6a"
GAME_ROW_A = "#161c2e"
GAME_ROW_B = "#131828"
GAME_DIVIDER = "#1e2840"
GAME_SCRIPTED_LOC = "#7ec8e3"
# HOI4 text color codes (§Y, §R, ...)
GAME_CODE_Y = "#e0c060"
GAME_CODE_R = "#e05050"
GAME_CODE_G = "#50c878"
GAME_CODE_B = "#5090e0"
GAME_CODE_W = "#e8e8e8"
GAME_CODE_LB = "#8ab4d4"
GAME_CODE_LG = "#80c080"
GAME_CODE_T = "#c060c0"
GAME_CODE_H = "#e0a030"
GAME_CODE_L = "#aaaaaa"
FIXED_COLORS = frozenset(
    {
        SHADOW,
        TRANSPARENT_KEY,
        GAME_EVENT_WIN_BG,
        GAME_EVENT_PIC_BG,
        GAME_EVENT_BORDER,
        GAME_EVENT_DIVIDER,
        GAME_EVENT_INNER,
        GAME_EVENT_BADGE,
        GAME_EVENT_BODY_BG,
        GAME_EVENT_OPT_BG,
        GAME_EVENT_OPT_BORDER,
        GAME_EVENT_OPT_TEXT,
        GAME_TEXT,
        GAME_TEXT_DIM,
        GAME_PANEL_BG,
        GAME_HEADER_BG,
        GAME_TILE,
        GAME_TILE_BORDER,
        GAME_ROW_A,
        GAME_ROW_B,
        GAME_DIVIDER,
        GAME_SCRIPTED_LOC,
        GAME_CODE_Y,
        GAME_CODE_R,
        GAME_CODE_G,
        GAME_CODE_B,
        GAME_CODE_W,
        GAME_CODE_LB,
        GAME_CODE_LG,
        GAME_CODE_T,
        GAME_CODE_H,
        GAME_CODE_L,
    }
)

# Grid / layout
XGRID = 96  # hoi4modutilities exact: xGridSize=96
YGRID = 130  # yGridSize=130
BOX = 52  # focus card rendered size

# Icon list
ICONS = [
    "⚔",
    "🛡",
    "🏭",
    "🌾",
    "💰",
    "🔬",
    "⚙",
    "🗺",
    "✊",
    "🏛",
    "★",
    "⚡",
    "🐉",
    "🎖",
    "📜",
    "🔔",
    "🌊",
    "🔥",
    "❄",
    "☠",
]


# ── Color math ───────────────────────────────────────────────────────
def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def mix(a: str, b: str, amount: float) -> str:
    """Blend ``amount`` of *b* into *a* (0 keeps *a*, 1 gives *b*)."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return _hex(
        (
            round(ra + (rb - ra) * amount),
            round(ga + (gb - ga) * amount),
            round(ba + (bb - ba) * amount),
        )
    )


def _luminance(color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _rgb(color)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio between two colors, from 1 to 21."""
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _unique(colors: dict[str, str]) -> dict[str, str]:
    """Nudge a repeated value by the smallest blue step until every role differs."""
    used = set(FIXED_COLORS)
    out = {}
    for role in ROLES:
        r, g, b = _rgb(colors[role])
        candidates = (
            _hex((r, g, b + step))
            for distance in range(256)
            for step in (distance, -distance)
            if 0 <= b + step <= 255
        )
        out[role] = next(color for color in candidates if color not in used)
        used.add(out[role])
    return out


def _derive(spec: dict[str, str]) -> dict[str, str]:
    """Fill every role from a theme's anchors. Tints mix accents into panels."""
    panel, text = spec["BG_PANEL"], spec["TEXT"]
    colors = dict(spec)
    for accent in ("BLUE", "RED", "GREEN", "ORANGE", "YELLOW", "CYAN", "PURPLE"):
        colors.setdefault(f"{accent}_BG", mix(panel, spec[accent], 0.16))
        colors.setdefault(f"{accent}_BD", mix(panel, spec[accent], 0.36))
    for accent, light in (("BLUE", 0.3), ("RED", 0.45), ("GREEN", 0.3)):
        colors.setdefault(f"{accent}_LIGHT", mix(spec[accent], text, light))
    colors.setdefault("BLUE_PALE", mix(spec["BLUE"], text, 0.6))
    colors.setdefault("GREEN_PALE", mix(spec["GREEN"], text, 0.55))
    colors.setdefault("ORANGE_LIGHT", mix(spec["ORANGE"], text, 0.22))
    colors.setdefault("YELLOW_LIGHT", mix(spec["YELLOW"], text, 0.3))
    colors.setdefault("PURPLE_LIGHT", mix(spec["PURPLE"], text, 0.3))
    colors.setdefault("RED_DEEP", mix(panel, spec["RED"], 0.5))
    colors.setdefault("GREEN_BG", mix(panel, spec["GREEN"], 0.42))
    colors.setdefault("GREEN_BG_DIM", mix(panel, spec["GREEN"], 0.12))
    colors.setdefault("GREEN_DIM", mix(panel, spec["GREEN"], 0.55))
    colors.setdefault("RULER_BG", mix(spec["CANVAS_BG"], spec["GREEN"], 0.06))
    colors.setdefault("RULER_A", mix(spec["CANVAS_BG"], spec["GREEN"], 0.65))
    colors.setdefault("RULER_B", mix(spec["CANVAS_BG"], spec["GREEN"], 0.42))
    colors.setdefault("RULER_ORIGIN", spec["GREEN"])
    return _unique(colors)


@dataclass(frozen=True)
class Theme:
    """One selectable palette."""

    id: str
    name: str
    colors: dict[str, str]


_DARK_PROFESSIONAL = {role: globals()[role] for role in ROLES}

# Nord: https://www.nordtheme.com/docs/colors-and-palettes (nord0-nord15).
_NORD = _derive(
    {
        "BG_DEEP": "#242933",
        "BG_DARK": "#2e3440",
        "HEADER_BG": "#2a303b",
        "CANVAS_BG": "#292e39",
        "BG_PANEL": "#333a47",
        "FC_BG": "#3b4252",
        "BG_HOVER": "#394050",
        "BG_CARD": "#363d4b",
        "GRID_MINOR": "#323845",
        "GRID_MAJOR": "#3d4454",
        "BORDER": "#434c5e",
        "BORDER_G": "#4c566a",
        "TEXT_FAINT": "#616e88",
        "TEXT_DIM": "#8a96ad",
        "TEXT_MUTED": "#aeb7c6",
        "TEXT_SOFT": "#d8dee9",
        "TEXT": "#e5e9f0",
        "GOLD_LT": "#eceff4",
        "ON_ACCENT": "#20242c",
        "SIDEBAR_BG": "#2b303b",
        # Selection, sidebar highlight and red are a shade off nord10 and
        # nord11 so text and errors keep WCAG contrast on these panels.
        "SIDEBAR_ACTIVE": "#41618a",
        "SIDEBAR_MUTED": "#a3b4c8",
        "SIDEBAR_DIVIDER": "#3c4354",
        "SEL_BG": "#46638a",
        "FC_SEL": "#3f5170",
        "BLUE": "#81a1c1",
        "RED": "#d0727b",
        "GREEN": "#a3be8c",
        "ORANGE": "#d08770",
        "AMBER": "#e0a46e",
        "YELLOW": "#ebcb8b",
        "GOLD": "#e5c07b",
        "CYAN": "#88c0d0",
        "TEAL": "#8fbcbb",
        "PURPLE": "#b48ead",
        "PURPLE_DEEP": "#a97ea2",
        "INDIGO": "#9aa5ce",
        "SYN_KEYWORD": "#81a1c1",
        "SYN_VALUE": "#8fbcbb",
        "SYN_NUMBER": "#b48ead",
        "SYN_COMMENT": "#616e88",
        "SYN_STRING": "#a3be8c",
        "SYN_GFX": "#88c0d0",
        "SYN_SCOPE": "#5e81ac",
    }
)

# Monokai: Wimer Hazenberg's original Monokai.tmTheme,
# https://gist.github.com/ntwb/7316a3b610ede7e4fd51871fb00bf3f3 . The darker
# chrome (#1e1f1c) and list hover (#414339) follow VS Code's bundled Monokai.
_MONOKAI = _derive(
    {
        "BG_DEEP": "#1e1f1c",
        "BG_DARK": "#272822",
        "HEADER_BG": "#23241f",
        "CANVAS_BG": "#22231e",
        "BG_PANEL": "#2d2e27",
        "FC_BG": "#34352d",
        "BG_HOVER": "#414339",
        "BG_CARD": "#3e3d32",
        "GRID_MINOR": "#2f302a",
        "GRID_MAJOR": "#3b3c35",
        "BORDER": "#49483e",
        "BORDER_G": "#575649",
        "TEXT_FAINT": "#6b6955",
        "TEXT_DIM": "#8f8a74",
        "TEXT_MUTED": "#b0ab95",
        "TEXT_SOFT": "#cfcfc2",
        "TEXT": "#f8f8f2",
        "GOLD_LT": "#f8f8f0",
        "ON_ACCENT": "#1a1b18",
        "SIDEBAR_BG": "#22231f",
        "SIDEBAR_ACTIVE": "#5b5a4c",
        "SIDEBAR_MUTED": "#b8b39c",
        "SIDEBAR_DIVIDER": "#3a3930",
        "SEL_BG": "#49483e",
        "FC_SEL": "#4f4e40",
        "BLUE": "#66d9ef",
        "RED": "#f92672",
        "GREEN": "#a6e22e",
        "ORANGE": "#fd971f",
        "AMBER": "#fdb32f",
        "YELLOW": "#e6db74",
        "GOLD": "#e6c547",
        "CYAN": "#66d9ef",
        "TEAL": "#78dcb4",
        "PURPLE": "#ae81ff",
        "PURPLE_DEEP": "#9d6cf5",
        "INDIGO": "#8f9cff",
        "SYN_KEYWORD": "#f92672",
        "SYN_VALUE": "#ae81ff",
        "SYN_NUMBER": "#ae81ff",
        "SYN_COMMENT": "#75715e",
        "SYN_STRING": "#e6db74",
        "SYN_GFX": "#a6e22e",
        "SYN_SCOPE": "#66d9ef",
    }
)

# Cursor Dark: Cursor ships no public theme file. These follow the community
# extraction of "Cursor Dark Anysphere v0.0.3", the palette before Cursor 3.31:
# https://github.com/nexmoe/cursor-themes-for-zed (vscode-themes/
# cursor-dark-color-theme.json). Its translucent text and borders are
# flattened onto #141414 and #181818.
_CURSOR_DARK = _derive(
    {
        "BG_DEEP": "#101010",
        "BG_DARK": "#141414",
        "HEADER_BG": "#161616",
        "CANVAS_BG": "#181818",
        "BG_PANEL": "#1c1c1c",
        "FC_BG": "#222222",
        "BG_HOVER": "#2d2d2d",
        "BG_CARD": "#262626",
        "GRID_MINOR": "#1f1f1f",
        "GRID_MAJOR": "#2a2a2a",
        "BORDER": "#2e2e2e",
        "BORDER_G": "#3a3a3a",
        "TEXT_FAINT": "#636363",
        "TEXT_DIM": "#898989",
        "TEXT_MUTED": "#a8a8a8",
        "TEXT_SOFT": "#c4c4c4",
        "TEXT": "#d4d4d4",
        "GOLD_LT": "#e4e4e4",
        "ON_ACCENT": "#0c0c0c",
        "SIDEBAR_BG": "#141414",
        "SIDEBAR_ACTIVE": "#333333",
        "SIDEBAR_MUTED": "#8d8d8d",
        "SIDEBAR_DIVIDER": "#242424",
        "SEL_BG": "#3e3e3e",
        "FC_SEL": "#2b3a4a",
        "BLUE": "#81a1c1",
        "RED": "#e34671",
        "GREEN": "#3fa266",
        "ORANGE": "#d2943e",
        "AMBER": "#f1b467",
        "YELLOW": "#ebc88d",
        "GOLD": "#e5c07b",
        "CYAN": "#88c0d0",
        "TEAL": "#82d2ce",
        "PURPLE": "#aaa0fa",
        "PURPLE_DEEP": "#9b8ef5",
        "INDIGO": "#87c3ff",
        "SYN_KEYWORD": "#82d2ce",
        "SYN_VALUE": "#aaa0fa",
        "SYN_NUMBER": "#ebc88d",
        "SYN_COMMENT": "#6d6d6d",
        "SYN_STRING": "#e394dc",
        "SYN_GFX": "#efb080",
        "SYN_SCOPE": "#87c3ff",
    }
)

THEMES = {
    theme.id: theme
    for theme in (
        Theme(DEFAULT_THEME, "Dark Professional", _DARK_PROFESSIONAL),
        Theme("cursor_dark", "Cursor Dark", _CURSOR_DARK),
        Theme("monokai", "Monokai", _MONOKAI),
        Theme("nord", "Nord", _NORD),
    )
}

_current = DEFAULT_THEME


def resolve_theme_id(theme_id: object) -> str:
    """Return *theme_id* if it names a theme, else the default."""
    return (
        theme_id if isinstance(theme_id, str) and theme_id in THEMES else DEFAULT_THEME
    )


def current_theme_id() -> str:
    return _current


def apply_theme(theme_id: object) -> dict[str, str]:
    """Rebind every role to *theme_id*'s palette; return the old-to-new map."""
    global _current  # pylint: disable=global-statement
    new_id = resolve_theme_id(theme_id)
    old, new = THEMES[_current].colors, THEMES[new_id].colors
    namespace = globals()
    namespace.update(new)
    for alias, role in ALIASES.items():
        namespace[alias] = new[role]
    _current = new_id
    return {old[role]: new[role] for role in ROLES if old[role] != new[role]}


__all__ = [
    "ALIASES",
    "BOX",
    "DEFAULT_THEME",
    "FIXED_COLORS",
    "ICONS",
    "ROLES",
    "THEMES",
    "Theme",
    "XGRID",
    "YGRID",
    "apply_theme",
    "contrast",
    "current_theme_id",
    "mix",
    "resolve_theme_id",
]
