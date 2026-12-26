"""Scrolling list of blocks with different heights that builds only what shows."""

from __future__ import annotations

import tkinter as tk
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from itertools import accumulate

from hoi4cm.ui import theme
from hoi4cm.ui.chrome_style import ThemedScrollbar

_SCROLL_STEP = 20


@dataclass(frozen=True)
class Block:
    """One entry of a VirtualBlockList.

    ``build`` creates the block's widget inside the given parent. Blocks that
    share a ``size_key`` must have the same height: only the first is measured.
    ``see`` finds a block by its ``key``.
    """

    build: Callable[[tk.Misc], tk.Widget]
    size_key: Hashable
    gap_before: int = 0
    key: Hashable = None


def visible_block_range(
    tops: Sequence[int],
    bottoms: Sequence[int],
    top: float,
    viewport_height: int,
    *,
    overscan: int = 0,
) -> range:
    """Indexes of the blocks that touch the viewport, widened by overscan pixels."""
    first = bisect_right(bottoms, top - overscan)
    last = bisect_left(tops, top + viewport_height + overscan)
    return range(first, max(first, last))


def scroll_to_show(
    top: int, bottom: int, view_top: float, view_height: int, step: int
) -> int | None:
    """Where the view has to start to show a block, or None when it shows already.

    The view moves as little as possible, in whole steps.
    """
    if top < view_top or bottom - top > view_height:
        return top // step * step
    if bottom > view_top + view_height:
        return -((view_height - bottom) // step) * step
    return None


class VirtualBlockList(tk.Frame):
    """Build blocks as they scroll into view and destroy them as they leave.

    The scrolled content is canvas space, not a widget. No widget grows with the
    number of blocks, so the list can pass the 32,767 px limit on X11 windows.
    """

    def __init__(
        self,
        master: tk.Misc,
        *,
        padx: int = 0,
        overscan: int = 80,
        background: str | None = None,
    ) -> None:
        background = background or theme.BG_DARK
        super().__init__(master, bg=background)
        self._padx = padx
        self._overscan = overscan
        self._blocks: tuple[Block, ...] = ()
        self._tops: list[int] = []
        self._bottoms: list[int] = []
        self._total = 0
        self._live: dict[int, tuple[int, tk.Widget]] = {}
        self._wanted: Hashable = None
        self._refresh_job: str | None = None

        self.canvas = tk.Canvas(
            self, bg=background, highlightthickness=0, yscrollincrement=_SCROLL_STEP
        )
        self.scrollbar = ThemedScrollbar(self, command=self._scroll)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", self._schedule_refresh)
        self._bind_wheel(self.canvas)
        self.bind("<Destroy>", self._on_destroy, add="+")

    @property
    def block_count(self) -> int:
        return len(self._blocks)

    @property
    def live_count(self) -> int:
        return len(self._live)

    def set_blocks(self, blocks: Sequence[Block], *, bottom_padding: int = 0) -> None:
        # Measuring runs idle callbacks, refresh() among them, so the old blocks
        # stay in place until the new ones are measured.
        heights = self._measure(blocks)
        for index in list(self._live):
            self._drop(index)
        self._blocks = tuple(blocks)
        ends = list(
            accumulate(
                block.gap_before + heights[block.size_key] for block in self._blocks
            )
        )
        self._bottoms = ends
        self._tops = [
            end - heights[block.size_key]
            for end, block in zip(ends, self._blocks, strict=True)
        ]
        self._total = ends[-1] + bottom_padding if ends else 0
        self.canvas.configure(scrollregion=(0, 0, 0, self._total))
        self._schedule_refresh()

    def _measure(self, blocks: Sequence[Block]) -> dict[Hashable, int]:
        """Height per size key, read from one throwaway sample of each."""
        samples = {}
        for block in blocks:
            if block.size_key not in samples:
                samples[block.size_key] = block.build(self.canvas)
        self.update_idletasks()
        heights = {key: widget.winfo_reqheight() for key, widget in samples.items()}
        for widget in samples.values():
            widget.destroy()
        return heights

    def see(self, key: Hashable) -> None:
        """Scroll to the block with this key, unless all of it shows already.

        Call this after ``set_blocks``. A list that isn't on the screen yet scrolls
        as soon as it is.
        """
        self._wanted = key
        self._schedule_refresh()

    def _scroll_to_wanted(self) -> None:
        height = self.canvas.winfo_height()
        if self._wanted is None or height <= 1:
            return
        keys = [block.key for block in self._blocks]
        if self._wanted in keys:
            index = keys.index(self._wanted)
            top, bottom = self._tops[index], self._bottoms[index]
            view_top = self.canvas.canvasy(0)
            start = scroll_to_show(top, bottom, view_top, height, _SCROLL_STEP)
            if start is not None:
                self.canvas.yview_moveto(start / self._total)
        self._wanted = None

    def refresh(self) -> None:
        self._refresh_job = None
        self._scroll_to_wanted()
        visible = visible_block_range(
            self._tops,
            self._bottoms,
            self.canvas.canvasy(0),
            self.canvas.winfo_height(),
            overscan=self._overscan,
        )
        for index in [index for index in self._live if index not in visible]:
            self._drop(index)
        width = max(1, self.canvas.winfo_width() - 2 * self._padx)
        for index in visible:
            if index not in self._live:
                self._realize(index)
            self.canvas.itemconfigure(self._live[index][0], width=width)

    def _realize(self, index: int) -> None:
        widget = self._blocks[index].build(self.canvas)
        self._bind_wheel(widget)
        item = self.canvas.create_window(
            self._padx,
            self._tops[index],
            window=widget,
            anchor="nw",
            height=self._bottoms[index] - self._tops[index],
        )
        self._live[index] = (item, widget)

    def _drop(self, index: int) -> None:
        item, widget = self._live.pop(index)
        self.canvas.delete(item)
        widget.destroy()

    def _bind_wheel(self, widget: tk.Misc) -> None:
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(event, self._mousewheel)
        for child in widget.winfo_children():
            self._bind_wheel(child)

    def _mousewheel(self, event) -> str:
        up = event.num == 4 or event.delta > 0
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(-2 if up else 2, "units")
            self._schedule_refresh()
        return "break"

    def _scroll(self, *args) -> None:
        self.canvas.yview(*args)
        self._schedule_refresh()

    def _schedule_refresh(self, _event=None) -> None:
        if self._refresh_job is None:
            self._refresh_job = self.after_idle(self.refresh)

    def _on_destroy(self, event) -> None:
        if event.widget is self and self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
            self._refresh_job = None


__all__ = ["Block", "VirtualBlockList", "scroll_to_show", "visible_block_range"]
