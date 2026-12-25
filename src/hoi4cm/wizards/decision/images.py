"""The icons and pictures the Decision Maker shows."""

import tkinter as tk
from typing import Any

from hoi4cm.core.image import PIL_OK
from hoi4cm.core.logger import get_logger
from hoi4cm.ui.image_broker import ImageTransform, decode_image, realize_photo_image
from hoi4cm.wizards._graphics import category_picture_path, decision_icon_path


class ImageLabel(tk.Label):
    """A label that keeps its image, because Tk drops one without a reference."""

    def __init__(self, master: tk.Misc, image: Any, **options: Any) -> None:
        super().__init__(master, image=image, **options)
        self.kept_image = image


class DecisionImages:
    """Finds and decodes the images of one window, each of them once."""

    def __init__(self, app: Any, win: tk.Toplevel) -> None:
        self.app = app
        self._cache: dict[tuple[str, int, bool], Any] = {}
        app.wiz_img_caches.register_window_cache(self._cache)
        _bind_cache_release(win, app, self._cache)

    def icon(self, gfx_key: str, size: int) -> Any:
        """The square icon of a record, or None when the mod has no such image."""
        return self._load(gfx_key, size, picture=False)

    def picture(self, gfx_key: str, size: int) -> Any:
        """A category's picture in its own proportions, at most ``size`` pixels."""
        return self._load(gfx_key, size, picture=True)

    def _load(self, gfx_key: str, size: int, *, picture: bool) -> Any:
        if not gfx_key or not PIL_OK:
            return None
        key = gfx_key, size, picture
        image = self._cache.get(key)
        if image is None:
            find = category_picture_path if picture else decision_icon_path
            path = find(self.app.index, gfx_key)
            if not path:
                get_logger("ico").debug("no image for %r", gfx_key)
                return None
            transform = ImageTransform((size, size), preserve_aspect=picture)
            try:
                image = realize_photo_image(decode_image(path, transform))
            except OSError as exc:
                get_logger("ico").warning("%s", exc)
                return None
            self._cache[key] = image
        return image


def _bind_cache_release(win: tk.Toplevel, app: Any, cache: dict) -> None:
    """Release a window's image cache when the window itself is destroyed.

    That covers every way a window goes: its close button, a direct destroy() and
    the end of its parent.
    """
    # A tag of the window's own, so destroying a child widget does not run this.
    tag = f"DecisionCacheRelease{id(cache)}"
    win.bindtags((tag, *win.bindtags()))
    win.bind_class(
        tag, "<Destroy>", lambda _e: app.wiz_img_caches.release_window_cache(cache)
    )
