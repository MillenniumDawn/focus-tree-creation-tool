"""Fast decoding of the uncompressed DDS layouts that HOI4 mods use.

Pillow decodes an uncompressed DDS file one pixel at a time in Python, whatever
its layout. That takes about 100 times longer than a block copy and holds the
GIL, so a decode on a worker thread still froze the window. Two layouts are plain
BGR data that Pillow can copy in one go. All others go to Pillow's own decoder.
"""

from PIL import Image
from PIL.DdsImagePlugin import DdsRgbDecoder

# (bits per pixel, channel masks) -> Pillow raw mode
_RAW_MODES = {
    (32, (0xFF0000, 0xFF00, 0xFF, 0xFF000000)): "BGRA",
    (24, (0xFF0000, 0xFF00, 0xFF)): "BGR",
}


class FastDdsRgbDecoder(DdsRgbDecoder):
    """Copy a known layout as a block, and leave the rest to Pillow."""

    def decode(self, buffer):
        raw_mode = _RAW_MODES.get(self.args)
        if raw_mode is None or self.fd is None:
            return super().decode(buffer)
        size = self.state.xsize * self.state.ysize * len(raw_mode)
        self.set_as_raw(self.fd.read(size), raw_mode)
        return -1, 0


def register() -> None:
    """Make every ``Image.open`` of an uncompressed DDS file use the fast path."""
    Image.register_decoder("dds_rgb", FastDdsRgbDecoder)


__all__ = ["FastDdsRgbDecoder", "register"]
