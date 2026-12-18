"""App-wide widget polish: indicator images and the source rules behind it."""

import re
import struct
import zlib
from pathlib import Path

from hoi4cm.ui import chrome_style, theme

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [ROOT / "hoi4_content_maker.py", *sorted((ROOT / "src").rglob("*.py"))]


def _decode(png: bytes) -> tuple[int, int, list[tuple[int, ...]]]:
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = struct.unpack(">II", png[16:24])
    data = b""
    pos = 8
    while pos < len(png):
        (length,) = struct.unpack(">I", png[pos : pos + 4])
        kind = png[pos + 4 : pos + 8]
        if kind == b"IDAT":
            data += png[pos + 8 : pos + 8 + length]
        pos += 12 + length
    raw = zlib.decompress(data)
    stride = 1 + width * 4
    pixels: list[tuple[int, ...]] = []
    for y in range(height):
        row = raw[y * stride + 1 : (y + 1) * stride]
        pixels.extend(tuple(row[x * 4 : x * 4 + 4]) for x in range(width))
    return width, height, pixels


def test_indicators_are_antialiased_circles_with_a_label_gap():
    width, height, pixels = _decode(chrome_style._indicator_data()["radio_off"])
    size = chrome_style._size
    assert height == size
    assert width > size  # transparent columns separate indicator and label
    alphas = {pixel[3] for pixel in pixels}
    assert 0 in alphas and 255 in alphas
    assert alphas - {0, 255}, "edges should be partly transparent"
    assert pixels[0][3] == 0  # corner outside the circle
    assert pixels[-1][3] == 0  # gap column


def test_indicators_follow_the_theme():
    before = chrome_style._indicator_data()
    try:
        theme.apply_theme("nord")
        after = chrome_style._indicator_data()
    finally:
        theme.apply_theme(theme.DEFAULT_THEME)
    assert set(before) == {"radio_off", "radio_on", "check_off", "check_on"}
    assert all(data != after[name] for name, data in before.items())


def test_on_and_off_states_differ():
    data = chrome_style._indicator_data()
    assert data["radio_on"] != data["radio_off"]
    assert data["check_on"] != data["check_off"]


def test_scrollbars_are_themed_everywhere():
    # tk.Scrollbar is native on Windows and ignores every color option.
    offenders = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in SOURCES
        if path.name != "chrome_style.py"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"(?<![\w.])tk\.Scrollbar\(", line)
    ]
    assert offenders == []


def test_ui_fonts_come_from_the_theme():
    # One UI family and one code family; the splash keeps its own look.
    literal = re.compile(r"""["'](Helvetica|Courier|Segoe UI|Arial|Consolas)["']""")
    offenders = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in SOURCES
        if path.name not in ("theme.py", "splash.py")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if literal.search(line)
    ]
    assert offenders == []
