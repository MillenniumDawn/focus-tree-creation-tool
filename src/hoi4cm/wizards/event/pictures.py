"""The GFX Picker tab of the Event Maker, and the picture browser."""

import os
import tkinter as tk
from collections.abc import Callable
from functools import reduce
from tkinter import filedialog
from typing import TYPE_CHECKING

from hoi4cm.core import tr
from hoi4cm.ui import (
    ThumbnailItem,
    VirtualThumbnailGrid,
    open_folder_gfx_browser,
    theme,
)
from hoi4cm.ui.widgets import Debouncer
from hoi4cm.wizards._graphics import (
    browser_folders,
    collect_image_pairs,
    event_picture_path,
    image_size,
)
from hoi4cm.wizards.event.records import EventRecord, picture_size

if TYPE_CHECKING:
    from hoi4cm.wizards.event.window import EventWizard

# What the names of pictures start with. The labels of the thumbnails leave it out.
_PREFIXES = ("GFX_report_event_", "GFX_news_event_", "GFX_event_", "GFX_")
_THUMBNAIL_SIZE = (80, 70)


def _tile_label(item: ThumbnailItem) -> str:
    name = reduce(str.removeprefix, _PREFIXES, item.key)
    return f"{name[:16]}..." if len(name) > 16 else name


class EventPictures:
    """The mod's event pictures, and the two ways to pick one of them."""

    _grid: VirtualThumbnailGrid
    # The labels of the tab: the size a picture should have, whether the event's
    # picture has it, how many pictures the grid shows, and the event's picture.
    _expected: tk.Label
    _size_note: tk.Label
    _count: tk.Label
    _name: tk.Label

    def __init__(self, wizard: EventWizard) -> None:
        self.wizard = wizard
        self.app = wizard.app
        self.win = wizard.win
        self._query = tk.StringVar(self.win)
        # The type of event and the search the thumbnails are for.
        self._listed: tuple[str, str] | None = None

    def path(self, gfx_key: str) -> str | None:
        """The image of an event picture, when the loaded mod has it."""
        if not gfx_key or not self.app.index.loaded:
            return None
        return event_picture_path(self.app.index, self._folder(), gfx_key)

    def _folder(self) -> str:
        """Where the loaded mod has its event pictures, or "" when it has none."""
        index = self.app.index
        if not index.loaded or not index.root:
            return ""
        folder = os.path.join(index.root, self.app.app_config.path_event_pictures)
        return folder if os.path.isdir(folder) else ""

    def _event(self) -> EventRecord:
        """The selected event, or a blank one."""
        return self.wizard.selected or EventRecord("", picture="")

    def browse(self, pick: Callable[[str], None]) -> None:
        """Let the user pick from the folders of event pictures in a dialog."""
        prefix = self._event().picture_prefix
        catalog = self.app.index.graphics_catalog
        folder = self._folder()
        if not folder:
            catalog = None
            folder = filedialog.askdirectory(
                title=tr(
                    "filedialog.select_event_pictures",
                    "Select event pictures folder  (gfx/event_pictures/)",
                ),
                parent=self.win,
            )
            if not folder:
                return
        folders = browser_folders(folder, "[event_pictures]", catalog=catalog)
        open_folder_gfx_browser(
            self.win,
            title=tr(
                "gfx.browser.event_pictures_title", "GFX Browser  -  Event Pictures"
            ),
            folders=folders or [("[selected folder]", folder)],
            collect_pairs=lambda path, search: collect_image_pairs(
                path, prefix, search=search, catalog=catalog
            ),
            on_select=pick,
            label_prefixes=_PREFIXES,
            image_size=_THUMBNAIL_SIZE,
            preserve_aspect=True,
        )

    # The tab

    def build(self, parent: tk.Frame) -> None:
        """Build the tab. ``refresh`` fills it."""
        header = tk.Frame(parent, bg=theme.BG_DARK)
        header.pack(fill="x")
        tk.Label(
            header,
            text=tr("event.picture_browser_header", "  EVENT PICTURE BROWSER"),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9, "bold"),
            pady=6,
        ).pack(side="left")
        self._expected = tk.Label(
            header,
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
            padx=8,
        )
        self._expected.pack(side="right")
        tk.Frame(parent, bg=theme.BORDER, height=1).pack(fill="x")
        self._build_filter(parent)
        self._size_note = tk.Label(
            parent,
            bg=theme.BG_DARK,
            font=(theme.UI_FONT, 8, "bold"),
            anchor="w",
            padx=10,
        )
        self._size_note.pack(fill="x")
        self._grid = VirtualThumbnailGrid(
            parent,
            image_size=_THUMBNAIL_SIZE,
            preserve_aspect=True,
            label_text=_tile_label,
            on_select=lambda item: self.wizard.form.set_picture(item.key),
            on_activate=lambda _item: self._finish(),
        )
        self._grid.pack(fill="both", expand=True)
        self._build_footer(parent)

    def _build_filter(self, parent: tk.Frame) -> None:
        row = tk.Frame(parent, bg=theme.BG_DARK)
        row.pack(fill="x", padx=8, pady=4)
        tk.Label(
            row,
            text=tr("common.filter", "Filter:"),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(side="left")
        tk.Entry(
            row,
            textvariable=self._query,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        ).pack(side="left", padx=6, fill="x", expand=True, ipady=3)
        self._query.trace_add("write", Debouncer(self.win, 300, self.refresh))
        self._count = tk.Label(
            row,
            text=tr("event.gfx_load_hint", "load a mod or Browse GFX >"),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
        )
        self._count.pack(side="right", padx=4)

    def _build_footer(self, parent: tk.Frame) -> None:
        row = tk.Frame(parent, bg=theme.BG_DARK)
        row.pack(fill="x", padx=8, pady=6)
        self._name = tk.Label(
            row, bg=theme.BG_DARK, fg=theme.BLUE, font=(theme.UI_FONT, 9)
        )
        self._name.pack(side="left", padx=4)
        tk.Button(
            row,
            text=tr("gfx.browse_gfx", "Browse GFX >"),
            command=lambda: self.browse(self.wizard.form.set_picture),
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            relief="flat",
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            padx=10,
            pady=4,
        ).pack(side="right", padx=4)
        tk.Button(
            row,
            text=tr("common.select_arrow", "Select ->"),
            command=self._finish,
            bg=theme.GREEN_BG,
            fg=theme.GREEN_PALE,
            relief="flat",
            font=(theme.UI_FONT, 10, "bold"),
            cursor="hand2",
            padx=14,
            pady=4,
        ).pack(side="right", padx=2)

    def _finish(self) -> None:
        """Go back to the preview. The event has the picture since the click on it."""
        self.wizard.preview.open_tab("preview")

    def refresh(self) -> None:
        """Show the pictures for the selected event, and mark the one it has."""
        event = self._event()
        self._list_pictures(event)
        self._grid.mark(event.picture)
        self._name.config(text=event.picture[-40:])
        width, height = picture_size(self.app.app_config, event)
        dims = {
            "w": width,
            "h": height,
            "profile": self.app.app_config.event_dim_active_profile,
        }
        self._expected.config(
            text=(
                tr(
                    "event.gfx.dims_news",
                    "news_event: {w}x{h}  profile: {profile}  GFX_news_event_*",
                    **dims,
                )
                if event.is_news
                else tr(
                    "event.gfx.dims_country",
                    "country_event: {w}x{h}  profile: {profile}  GFX_report_event_*",
                    **dims,
                )
            )
        )
        text, color = self._check_size(event, width, height)
        self._size_note.config(text=text, fg=color)

    def _check_size(
        self, event: EventRecord, width: int, height: int
    ) -> tuple[str, str]:
        """Whether the event's picture fits, and the color to say it in."""
        if not event.picture:
            return "", theme.TEXT_DIM
        path = self.path(event.picture)
        size = image_size(path) if path else None
        if size is None:
            return self._check_prefix(event, width, height)
        profile = self.app.app_config.event_dim_active_profile
        if size == (width, height):
            return (
                tr(
                    "event.gfx.compat_ok",
                    "  ok  {w}x{h} matches {profile} {type}",
                    w=width,
                    h=height,
                    profile=profile,
                    type=event.etype,
                ),
                theme.GREEN,
            )
        return (
            tr(
                "event.gfx.compat_size_mismatch",
                "  warn  {w}x{h} expected {expected_w}x{expected_h} ({profile})",
                w=size[0],
                h=size[1],
                expected_w=width,
                expected_h=height,
                profile=profile,
            ),
            theme.ORANGE,
        )

    @staticmethod
    def _check_prefix(event: EventRecord, width: int, height: int) -> tuple[str, str]:
        """What the name of a picture the mod doesn't have says about its size."""
        if event.picture.startswith(event.picture_prefix):
            return (
                tr(
                    "event.gfx.compat_prefix_ok",
                    "  ok  correct prefix (expected {w}x{h})",
                    w=width,
                    h=height,
                ),
                theme.GREEN,
            )
        if event.picture.startswith(_PREFIXES[:2]):
            return (
                (
                    tr(
                        "event.gfx.compat_report_prefix",
                        "  warn  GFX_report_event_* is for country_event",
                    )
                    if event.is_news
                    else tr(
                        "event.gfx.compat_news_prefix",
                        "  warn  GFX_news_event_* is for news_event",
                    )
                ),
                theme.ORANGE,
            )
        return (
            tr(
                "event.gfx.compat_load_mod",
                "  load mod to validate ({w}x{h})",
                w=width,
                h=height,
            ),
            theme.TEXT_DIM,
        )

    def _list_pictures(self, event: EventRecord) -> None:
        """Fill the grid, unless it has the right pictures already."""
        folder = self._folder()
        wanted = event.etype, self._query.get()
        if not folder or wanted == self._listed:
            return
        self._listed = wanted
        pairs = collect_image_pairs(
            folder,
            event.picture_prefix,
            search=self._query.get(),
            catalog=self.app.index.graphics_catalog,
        )
        self._grid.set_items([ThumbnailItem(name, path) for name, path in pairs])
        self._count.config(
            text=tr("gfx.icons_count", "{count} icons", count=len(pairs))
        )
