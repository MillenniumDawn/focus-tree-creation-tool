"""Uncompressed DDS files decode to the same pixels as with Pillow, in one copy."""

import struct

import pytest

from hoi4cm.core import image as image_module

Image = pytest.importorskip("PIL.Image")
DdsRgbDecoder = pytest.importorskip("PIL.DdsImagePlugin").DdsRgbDecoder
FastDdsRgbDecoder = pytest.importorskip("hoi4cm.core.dds").FastDdsRgbDecoder

WIDTH, HEIGHT = 16, 16
BGRA = (0xFF0000, 0xFF00, 0xFF, 0xFF000000)
RGBA = (0xFF, 0xFF00, 0xFF0000, 0xFF000000)


def _write_dds(path, bits, masks, *, missing_bytes=0):
    """An uncompressed DDS file whose bytes run through every channel value."""
    flags = 0x41 if len(masks) == 4 else 0x40
    pixel_format = struct.pack(
        "<8I", 32, flags, 0, bits, *masks, *([0] * (4 - len(masks)))
    )
    header = struct.pack("<7I", 124, 0x100F, HEIGHT, WIDTH, 0, 0, 0)
    header += bytes(44) + pixel_format + struct.pack("<5I", 0x1000, 0, 0, 0, 0)
    size = WIDTH * HEIGHT * bits // 8
    pixels = bytes(index * 7 % 256 for index in range(size - missing_bytes))
    path.write_bytes(b"DDS " + header + pixels)
    return path


def _pixels(path):
    with Image.open(path) as source:
        return source.mode, source.tobytes()


@pytest.mark.parametrize(
    ("bits", "masks"),
    [(32, BGRA), (24, BGRA[:3]), (32, RGBA), (16, (0xF800, 0x7E0, 0x1F))],
    ids=["bgra", "bgr", "rgba", "565"],
)
def test_pixels_match_pillow(tmp_path, monkeypatch, bits, masks):
    path = _write_dds(tmp_path / "icon.dds", bits, masks)
    fast = _pixels(path)

    monkeypatch.setitem(Image.DECODERS, "dds_rgb", DdsRgbDecoder)

    assert _pixels(path) == fast


def test_common_layout_is_not_decoded_pixel_by_pixel(tmp_path, monkeypatch):
    path = _write_dds(tmp_path / "icon.dds", 32, BGRA)

    def slow(*_args):
        raise AssertionError("decoded by Pillow's Python loop")

    monkeypatch.setattr(DdsRgbDecoder, "decode", slow)

    assert _pixels(path)[0] == "RGBA"


def test_truncated_file_raises_like_pillow(tmp_path):
    path = _write_dds(tmp_path / "icon.dds", 32, BGRA, missing_bytes=8)

    with pytest.raises(ValueError, match="not enough image data"):
        _pixels(path)


def test_importing_the_image_helper_registers_the_decoder():
    assert image_module.PIL_OK
    assert Image.DECODERS["dds_rgb"] is FastDdsRgbDecoder
