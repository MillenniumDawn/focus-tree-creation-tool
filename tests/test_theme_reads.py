"""Colors are read from the live theme, never frozen when a module loads.

``theme.apply_theme`` rebinds the roles. A value computed at import time, such
as a module constant, a class attribute or a default argument of a top-level
function or method, keeps the old color after a switch. Nested helpers are fine:
their defaults are evaluated each time the outer function runs.
"""

import ast
import re
from pathlib import Path

from hoi4cm.ui import theme

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [ROOT / "hoi4_content_maker.py"] + [
    path
    for path in sorted((ROOT / "src" / "hoi4cm").rglob("*.py"))
    if path.name != "theme.py"
]
HEX = re.compile(r"""["']#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?["']""")
FIXED = {
    name
    for name in dir(theme)
    if isinstance(getattr(theme, name), str)
    and getattr(theme, name) in theme.FIXED_COLORS
}


def _theme_reads(node):
    return [
        sub.attr
        for sub in ast.walk(node)
        if isinstance(sub, ast.Attribute)
        and isinstance(sub.value, ast.Name)
        and sub.value.id == "theme"
        and sub.attr not in FIXED
        and sub.attr.isupper()
    ]


def _frozen_reads(tree):
    """Theme reads evaluated once, when the module or class body runs."""
    found = []

    def visit_body(body):
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = stmt.args
                for default in [*args.defaults, *args.kw_defaults]:
                    if default is not None:
                        found.extend((stmt.lineno, r) for r in _theme_reads(default))
            elif isinstance(stmt, ast.ClassDef):
                visit_body(stmt.body)
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                found.extend((stmt.lineno, r) for r in _theme_reads(stmt))

    visit_body(tree.body)
    return found


def test_no_color_is_frozen_at_import():
    frozen = {}
    for path in SOURCES:
        reads = _frozen_reads(ast.parse(path.read_text(encoding="utf-8")))
        if reads:
            frozen[path.name] = reads
    assert frozen == {}


def test_no_hard_coded_colors_outside_the_theme():
    literals = {}
    for path in SOURCES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if HEX.search(line):
                literals.setdefault(path.name, []).append(number)
    assert literals == {}


def test_every_theme_role_read_exists():
    names = set(dir(theme))
    missing = set()
    for path in SOURCES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "theme"
                and node.attr not in names
            ):
                missing.add(f"{path.name}: theme.{node.attr}")
    assert missing == set()
