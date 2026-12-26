"""The tabs on the right of the Event Maker, and the in-game preview."""

import tkinter as tk
from collections import OrderedDict
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any

from hoi4cm.core import tr
from hoi4cm.ui import theme
from hoi4cm.ui.image_broker import ImageTransform, decode_image, realize_photo_image
from hoi4cm.ui.widgets import Debouncer
from hoi4cm.wizards._image_loader import TkImageLoader
from hoi4cm.wizards.event.records import EventRecord, picture_size

if TYPE_CHECKING:
    from hoi4cm.wizards.event.window import EventWizard

# How many decoded pictures to keep. A new size of the window needs new ones.
_KEPT_PICTURES = 24

# The file of a picture, and the size to fit it into.
type _PictureKey = tuple[str, tuple[int, int]]


def _decode(key: _PictureKey) -> object:
    path, size = key
    return decode_image(path, ImageTransform(size, preserve_aspect=True))


def _shorten(text: str, length: int) -> str:
    return text if len(text) <= length else f"{text[: length - 3]}..."


@dataclass(frozen=True)
class EventFrame:
    """Where the event window is on the canvas, and how much it is scaled."""

    left: int
    top: int
    width: int
    height: int
    # Where the picture ends and the text begins.
    divider: int
    scale: float

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def center(self) -> int:
        return self.left + self.width // 2

    def px(self, size: float) -> int:
        return int(size * self.scale)

    def font_size(self, size: int, least: int = 7) -> int:
        return max(least, self.px(size))


def fit_event_frame(
    canvas_width: int, canvas_height: int, *, is_news: bool
) -> EventFrame:
    """The largest event window that fits, up to a limit. News events are wider."""
    width, height, picture_height = (560, 280, 140) if is_news else (500, 420, 180)
    canvas_width, canvas_height = max(canvas_width, 280), max(canvas_height, 240)
    scale = min((canvas_width - 50) / width, (canvas_height - 60) / height, 1.2)
    width, height = int(width * scale), int(height * scale)
    top = max(30, (canvas_height - height - 30) // 2)
    return EventFrame(
        left=(canvas_width - width) // 2,
        top=top,
        width=width,
        height=height,
        divider=top + int(picture_height * scale),
        scale=scale,
    )


class EventPreview:
    """The tabs on the right: the preview and the GFX Picker."""

    def __init__(self, wizard: EventWizard) -> None:
        self.wizard = wizard
        self.app = wizard.app
        self._loader = TkImageLoader(wizard.win)
        # None for a picture that is still loading or can't be read.
        self._pictures: OrderedDict[_PictureKey, Any] = OrderedDict()
        self._tabs: dict[str, tuple[tk.Button, tk.Frame]] = {}
        parent = wizard.layout.preview
        bar = tk.Frame(parent, bg=theme.BG_DARK)
        bar.pack(fill="x")
        for tab, label in (
            ("preview", tr("event.tab.live_preview", "  LIVE PREVIEW  ")),
            ("pictures", tr("event.tab.gfx_picker", "  GFX PICKER  ")),
        ):
            button = tk.Button(
                bar,
                text=label,
                command=partial(self.open_tab, tab),
                font=(theme.UI_FONT, 9, "bold"),
                relief="flat",
                padx=10,
                pady=5,
                cursor="hand2",
            )
            button.pack(side="left")
            self._tabs[tab] = button, tk.Frame(parent, bg=theme.BG_DARK)
        tk.Frame(bar, bg=theme.BORDER, height=1).pack(fill="x", side="bottom")
        self._build_preview(self._tabs["preview"][1])
        wizard.pictures.build(self._tabs["pictures"][1])
        self.open_tab("preview")

    def _build_preview(self, parent: tk.Frame) -> None:
        tk.Label(
            parent,
            text=tr("event.preview_hint", "  approximate in-game appearance"),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 7, "italic"),
            pady=2,
        ).pack(fill="x")
        tk.Frame(parent, bg=theme.BORDER, height=1).pack(fill="x")
        self.canvas = tk.Canvas(parent, bg=theme.BG_DARK, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas.bind("<Configure>", Debouncer(self.canvas, 80, self.refresh))

    def open_tab(self, tab: str) -> None:
        self._tab = tab
        for name, (button, panel) in self._tabs.items():
            button.config(
                bg=theme.BORDER_G if name == tab else theme.BG_DARK,
                fg=theme.TEXT if name == tab else theme.TEXT_DIM,
            )
            if name == tab:
                panel.pack(fill="both", expand=True)
            else:
                panel.pack_forget()
        self.refresh()

    def refresh(self) -> None:
        """Show the selected event as it is now in the open tab."""
        if self._tab == "pictures":
            self.wizard.pictures.refresh()
        else:
            self._draw(self.wizard.selected)

    # The preview

    def _draw(self, event: EventRecord | None) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if event is None:
            canvas.create_text(
                max(width, 280) // 2,
                max(height, 240) // 2,
                text=tr(
                    "event.empty_preview", "+ Create or select an event\nto see preview"
                ),
                fill=theme.TEXT_DIM,
                font=(theme.UI_FONT, 11, "italic"),
                justify="center",
            )
            return
        frame = fit_event_frame(width, height, is_news=event.is_news)
        self._draw_window(frame)
        self._draw_picture(frame, event)
        self._draw_text(frame, event)
        self._draw_options(frame, event)
        self._draw_badges(frame, event)

    def _draw_window(self, frame: EventFrame) -> None:
        """The empty window with its shadow."""
        corners = frame.left, frame.top, frame.right, frame.bottom
        for offset in (8, 5, 3):
            self.canvas.create_rectangle(
                *(corner + offset for corner in corners), fill=theme.SHADOW, outline=""
            )
        self.canvas.create_rectangle(
            *corners,
            fill=theme.GAME_EVENT_WIN_BG,
            outline=theme.GAME_EVENT_BORDER,
            width=2,
        )
        self.canvas.create_rectangle(
            frame.left + 3,
            frame.top + 3,
            frame.right - 3,
            frame.bottom - 3,
            outline=theme.GAME_EVENT_INNER,
        )

    def _draw_picture(self, frame: EventFrame, event: EventRecord) -> None:
        top = frame.top + 2
        middle = (top + frame.divider) // 2
        self.canvas.create_rectangle(
            frame.left + 2,
            top,
            frame.right - 2,
            frame.divider,
            fill=theme.GAME_EVENT_PIC_BG,
            outline="",
        )
        size = frame.width - 4, frame.divider - frame.top - 4
        image = self._picture(event.picture, size)
        if image is None:
            self._draw_placeholder(frame, event, middle)
        else:
            self.canvas.create_image(frame.center, middle, image=image)
        for y, color, width in (
            (frame.divider, theme.GAME_EVENT_DIVIDER, 2),
            (frame.divider + 2, theme.GAME_EVENT_INNER, 1),
        ):
            self.canvas.create_line(
                frame.left + 1, y, frame.right - 1, y, fill=color, width=width
            )

    def _picture(self, gfx_key: str, size: tuple[int, int]) -> Any:
        """The picture, or None while it loads and when there is none to show."""
        path = self.wizard.pictures.path(gfx_key)
        if path is None:
            return None
        key = path, size
        if key in self._pictures:
            self._pictures.move_to_end(key)
            return self._pictures[key]
        self._pictures[key] = None
        if len(self._pictures) > _KEPT_PICTURES:
            self._pictures.popitem(last=False)
        self._loader.submit(
            key, _decode, realizer=realize_photo_image, apply=self._show_picture
        )
        return None

    def _show_picture(self, key: _PictureKey, image: object | None) -> None:
        self._pictures[key] = image
        self.refresh()

    def _draw_placeholder(
        self, frame: EventFrame, event: EventRecord, middle: int
    ) -> None:
        """The name of the picture, and the size it should have."""
        width, height = picture_size(self.app.app_config, event)
        half_width = min(frame.px(width * 0.55), frame.width - 24) // 2
        half_height = min(frame.px(height * 0.55), frame.divider - frame.top - 20) // 2
        self.canvas.create_rectangle(
            frame.center - half_width,
            middle - half_height,
            frame.center + half_width,
            middle + half_height,
            outline=theme.GAME_EVENT_BADGE,
            dash=(4, 3),
        )
        font_size = frame.font_size(8)
        self.canvas.create_text(
            frame.center,
            middle - frame.px(8),
            text=f"[ {_shorten(event.picture, 36)} ]",
            fill=theme.GAME_EVENT_BADGE,
            font=(theme.MONO_FONT, font_size),
            width=frame.width - 20,
        )
        self.canvas.create_text(
            frame.center,
            middle + frame.px(10),
            text=f"{width} × {height}",
            fill=theme.GAME_EVENT_INNER,
            font=(theme.MONO_FONT, max(6, font_size - 1)),
        )

    def _draw_text(self, frame: EventFrame, event: EventRecord) -> None:
        """The title and the description."""
        self.canvas.create_rectangle(
            frame.left + 2,
            frame.divider + 2,
            frame.right - 2,
            frame.bottom - 2,
            fill=theme.GAME_EVENT_BODY_BG,
            outline="",
        )
        title_size = frame.font_size(11, 8)
        title_top = frame.divider + frame.px(7)
        self.canvas.create_text(
            frame.center,
            title_top,
            text=(event.title_text or tr("event.preview.title", "Event Title")).upper(),
            fill=theme.GAME_TEXT_DIM,
            font=("Georgia", title_size, "bold"),
            anchor="n",
            width=frame.width - 24,
        )
        self.canvas.create_text(
            frame.left + 14,
            title_top + frame.px(title_size * 2.2),
            text=event.desc_text
            or tr("event.preview.description", "Event description."),
            fill=theme.GAME_TEXT,
            font=("Georgia", frame.font_size(9)),
            anchor="nw",
            width=frame.width - 28,
        )

    def _draw_options(self, frame: EventFrame, event: EventRecord) -> None:
        """The options as buttons, from the bottom of the window up."""
        height, gap = frame.px(26), frame.px(4)
        left, right = frame.left + 8, frame.right - 8
        count = max(1, len(event.options))
        top = frame.bottom - frame.px(12) - count * height - (count - 1) * gap
        line = top - frame.px(5)
        self.canvas.create_line(
            left, line, right, line, fill=theme.GAME_EVENT_OPT_BORDER
        )
        for option in event.options:
            self.canvas.create_rectangle(
                left,
                top,
                right,
                top + height,
                fill=theme.GAME_EVENT_OPT_BG,
                outline=theme.GAME_EVENT_OPT_BORDER,
            )
            self.canvas.create_text(
                (left + right) // 2,
                top + height // 2,
                text=_shorten(option["text"] or option["name"], 50),
                fill=theme.GAME_EVENT_OPT_TEXT,
                font=("Georgia", frame.font_size(9)),
            )
            top += height + gap

    def _draw_badges(self, frame: EventFrame, event: EventRecord) -> None:
        """The type of the event above the window, and whether it is major."""
        kind = "NEWS EVENT" if event.is_news else "COUNTRY EVENT"
        font = theme.MONO_FONT, frame.font_size(8), "bold"
        width = len(kind) * frame.px(6.5) + 12
        self.canvas.create_rectangle(
            frame.left,
            frame.top - 18,
            frame.left + width,
            frame.top,
            fill=theme.GAME_EVENT_WIN_BG,
            outline=theme.GAME_EVENT_BORDER,
        )
        self.canvas.create_text(
            frame.left + width // 2,
            frame.top - 9,
            text=kind,
            fill=theme.GAME_EVENT_BADGE,
            font=font,
        )
        if event.major:
            self.canvas.create_text(
                frame.right - 6,
                frame.top - 9,
                text=tr("event.preview.major", "★  MAJOR EVENT"),
                fill=theme.GOLD,
                font=font,
                anchor="e",
            )
