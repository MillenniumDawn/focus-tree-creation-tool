"""Theme presets: registration, one color per role, fallback and contrast."""

import re

import pytest

from hoi4cm.ui import theme

HEX = re.compile(r"^#[0-9a-f]{6}$")
PRESETS = ("dark_professional", "cursor_dark", "monokai", "nord")


@pytest.fixture(autouse=True)
def default_theme():
    theme.apply_theme(theme.DEFAULT_THEME)
    yield
    theme.apply_theme(theme.DEFAULT_THEME)


def test_four_presets_with_dark_professional_as_default():
    assert tuple(theme.THEMES) == PRESETS
    assert theme.DEFAULT_THEME == "dark_professional"
    assert [t.name for t in theme.THEMES.values()] == [
        "Dark Professional",
        "Cursor Dark",
        "Monokai",
        "Nord",
    ]


@pytest.mark.parametrize("theme_id", PRESETS)
def test_every_role_has_its_own_color(theme_id):
    colors = theme.THEMES[theme_id].colors

    assert set(colors) == set(theme.ROLES)
    assert all(HEX.match(value) for value in colors.values())
    # The recolor pass maps a widget's color back to its role by value.
    assert len(set(colors.values())) == len(theme.ROLES)
    # Fixed colors, including the Spotlight's transparent key, are never themed.
    assert not set(colors.values()) & theme.FIXED_COLORS


def test_dark_professional_keeps_the_declared_values():
    colors = theme.THEMES["dark_professional"].colors

    assert colors == {role: getattr(theme, role) for role in theme.ROLES}
    assert colors["BG_DARK"] == "#0d1117"
    assert colors["CANVAS_BG"] == "#111827"


@pytest.mark.parametrize("value", ["missing", "", None, 3, "NORD"])
def test_unknown_theme_falls_back_to_the_default(value):
    assert theme.resolve_theme_id(value) == theme.DEFAULT_THEME


def test_apply_theme_rebinds_roles_and_aliases_and_maps_old_to_new():
    before = {role: getattr(theme, role) for role in theme.ROLES}

    mapping = theme.apply_theme("nord")

    nord = theme.THEMES["nord"].colors
    assert theme.current_theme_id() == "nord"
    assert {role: getattr(theme, role) for role in theme.ROLES} == nord
    assert theme.PREREQ_COL == nord["BLUE"]
    assert theme.MUTEX_COL == nord["ORANGE"]
    assert mapping == {before[role]: nord[role] for role in theme.ROLES}

    theme.apply_theme("not-a-theme")

    assert theme.current_theme_id() == theme.DEFAULT_THEME
    assert {role: getattr(theme, role) for role in theme.ROLES} == before


def test_applying_the_current_theme_changes_nothing():
    assert theme.apply_theme(theme.DEFAULT_THEME) == {}


# (foreground, background, minimum WCAG ratio). 4.5 is body text; 3.0 is large
# text, focus rings and status colors.
PAIRS = [
    *(("TEXT", bg, 4.5) for bg in ("BG_DARK", "BG_PANEL", "BG_CARD", "CANVAS_BG")),
    ("TEXT", "FC_BG", 4.5),
    ("TEXT", "SEL_BG", 4.5),
    ("TEXT", "FC_SEL", 4.5),
    ("TEXT", "SIDEBAR_BG", 4.5),
    ("TEXT", "SIDEBAR_ACTIVE", 4.5),
    ("TEXT_MUTED", "BG_PANEL", 4.5),
    ("TEXT_DIM", "BG_PANEL", 3.0),
    ("TEXT_DIM", "BG_DARK", 3.0),
    ("BLUE", "BG_PANEL", 3.0),
    ("BLUE", "CANVAS_BG", 3.0),
    ("RED", "BG_PANEL", 3.0),
    ("GREEN", "BG_PANEL", 3.0),
    ("AMBER", "BG_PANEL", 3.0),
    ("YELLOW", "BG_PANEL", 3.0),
    ("ORANGE", "CANVAS_BG", 3.0),
    ("RED_LIGHT", "RED_BG", 4.5),
    ("GREEN_LIGHT", "GREEN_BG", 3.0),
    ("GOLD", "FC_BG", 3.0),
]


@pytest.mark.parametrize("theme_id", PRESETS)
@pytest.mark.parametrize(("fg", "bg", "minimum"), PAIRS)
def test_text_and_states_stay_readable(theme_id, fg, bg, minimum):
    colors = theme.THEMES[theme_id].colors

    assert theme.contrast(colors[fg], colors[bg]) >= minimum
