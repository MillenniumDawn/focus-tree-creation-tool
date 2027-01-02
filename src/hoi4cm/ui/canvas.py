"""Focus-tree canvas: rendering, pan/zoom, hit-testing and the minimap.

``App`` inherits :class:`CanvasMixin`, so the methods work on ``App`` state
(``self.cv``, ``self.focuses``, ``self.offset`` …).
"""

import math
import sys
import tkinter as tk
from collections.abc import Collection, Hashable, Iterable
from typing import TYPE_CHECKING, Any

from hoi4cm.core.i18n import tr
from hoi4cm.models import Focus, grid_number
from hoi4cm.ui import theme
from hoi4cm.ui.app_contracts import CanvasHost
from hoi4cm.ui.canvas_renderer import FocusCanvasBundle
from hoi4cm.ui.canvas_scheduler import DirtyRedrawState, RedrawChannel
from hoi4cm.ui.canvas_scroll import bind_wheel
from hoi4cm.ui.image_broker import ImageBroker
from hoi4cm.ui.scene_index import DEBUG_VALIDATE, SceneIndex
from hoi4cm.ui.shortcuts import ctrl_held, is_mac
from hoi4cm.ui.tasks import get_executor
from hoi4cm.ui.theme import (
    BOX,
    XGRID,
    YGRID,
)
from hoi4cm.ui.viewport import (
    MIN_ZOOM,
    edge_visible,
    focus_visible,
    visible_world_rect,
)

# Margin (canvas pixels, scaled by zoom) added around the viewport before
# culling: covers the card's shadow/glow overhang and the label drawn below
# it, so nothing pops in/out right at the screen edge.
_CULL_MARGIN_BOXES = 2
_FOCUS_LOD_ZOOM = 0.4
# Below this zoom a CFP marker is small enough (and its label already
# suppressed) that it's not worth drawing — matches the LOD floor above.
_CFP_MARKER_MIN_ZOOM = 0.3
# Screens of grid generated beyond the viewport on each side. The grid is only
# regenerated on zoom/resize/bounds change — a pan is a pure ``cv.move`` — so
# the margin is what keeps lines under the cursor during a pan that has not
# been released yet. One screen each way means a pan has to cross a whole
# viewport before it runs off the generated lattice.
_GRID_MARGIN_SCREENS = 1
# Link pool retention (#462): keep up to twice the visible edge items, never
# fewer than the floor, and trim the rest only after this many drawn frames in
# a row have needed less, so ordinary panning and zooming reuse items.
_LINE_POOL_FLOOR = 512
_LINE_POOL_TRIM_FRAMES = 30
# How far a touchpad goes for a notch of the wheel. Windows counts both alike, 120 for
# a notch, and macOS counts pixels.
_TOUCHPAD_NOTCH = 60 if sys.platform == "darwin" else 120


# What a part of the canvas was drawn from. An equal key means it is up to date.
type _DrawKey = tuple[object, ...]


def _spotlight_blocks_input(app):
    return getattr(getattr(app, "_focus_actions", None), "blocks_canvas", False) is True


if TYPE_CHECKING:

    class _CanvasState(CanvasHost):
        """Type-check-time base binding CanvasHost to the mixin."""

else:
    # Runtime base keeps ``Protocol`` out of ``App``'s MRO (see
    # tests/test_app_mixin_mro.py).
    _CanvasState = object


class CanvasMixin(_CanvasState):
    """Canvas rendering + interaction methods for :class:`App`.

    :meth:`_init_canvas_state` creates the state of the canvas, exactly once.
    ``CanvasHost`` in ``app_contracts.py`` lists what the host provides.
    """

    zoom: float  # the host sets it first

    _MM_WIDTH = 220
    _MM_HEIGHT = 150

    # Above this many loaded focuses, the minimap buckets dots to one per
    # occupied pixel cell and skips prereq lines (see _draw_minimap).
    _MM_DOWNSAMPLE_THRESHOLD = 2000

    def _init_canvas_state(self) -> None:
        """Create all canvas-owned state once."""
        self._multi_sel: set[int] = set()
        self._multisel_mode = False
        self.mutex_src: Focus | None = None
        self.mutex_mode = False
        self._temp_line: int | None = None
        self._pan_start: tuple[int, int] | None = None
        self._drag: dict[str, Any] = {}
        self._lines: list[int] = []
        self._lines_used = 0
        self._lines_excess_frames = 0
        self._lines_key: _DrawKey | None = None
        self._grid_on = True
        self._grid_pool: list[int] = []
        self._grid_used = 0
        self._grid_key: _DrawKey | None = None
        self._grid_item: int | None = None
        self._redraw_state = DirtyRedrawState()
        self._redraw_job: str | None = None
        self._lines_job: str | None = None
        self._scene_index = SceneIndex()
        self._rendering_frame = False
        self._focus_line_stack_dirty = False
        self._focus_bundles: dict[int, FocusCanvasBundle] = {}
        kinds = ("rectangle", "text", "line")
        self._coord_label_pools: dict[str, list[int]] = {kind: [] for kind in kinds}
        self._coord_label_styles: dict[str, list[dict[str, Any]]] = {
            kind: [] for kind in kinds
        }
        self._coord_label_used: dict[str, int] = dict.fromkeys(kinds, 0)
        self._coord_label_key: _DrawKey | None = None
        self._legend_pool: list[int] = []
        self._legend_used = 0
        self._legend_key: _DrawKey | None = None
        self._legend_stack_key: _DrawKey | None = None
        self._mm_visible = False
        self._mm_canvas: tk.Canvas | None = None  # made when it first shows
        self._mm_line_pool: list[int] = []
        self._mm_line_used = 0
        self._mm_dot_pool: list[int] = []
        self._mm_dot_used = 0
        self._mm_bounds_key: _DrawKey | None = None
        self._mm_content_key: _DrawKey | None = None
        # Placeholder bounds; recomputed before first read because
        # ``_mm_bounds_key`` starts at ``None`` (never a valid key).
        self._mm_world_bounds: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._mm_scale: float | None = None
        self._mm_origin = (0.0, 0.0)
        self._image_broker: ImageBroker | None = None
        self._image_poll_job: str | None = None
        self._focus_bounds_cache: tuple[_DrawKey | None, tuple[int, ...] | None] = (
            None,
            None,
        )
        # Sentinel item that survives external ``cv.delete("all")`` sweeps.
        self._canvas_probe = self._create_canvas_probe()

    def _create_canvas_probe(self) -> int:
        """Create the hidden sentinel line used to detect external deletes."""
        return self.cv.create_line(
            0, 0, 0, 0, state="hidden", tags=("focus", "canvas_probe")
        )

    def _bind_canvas(self):
        self._init_canvas_state()
        c = self.cv
        self._image_broker = ImageBroker(
            get_executor(self),
            generation=lambda: self.index.graphics_catalog.generation,
            on_dropped=self._on_broker_dropped,
        )
        lifecycle = self._lifecycle
        if lifecycle is not None:
            lifecycle.add_resource(self._close_canvas_tasks)
        c.bind("<ButtonPress-1>", self._lmb_dn)
        c.bind("<B1-Motion>", self._lmb_mv)
        c.bind("<ButtonRelease-1>", self._lmb_up)
        c.bind("<ButtonPress-2>", self._pan_pr)
        c.bind("<B2-Motion>", self._pan_mv)
        c.bind("<ButtonRelease-2>", self._pan_rl)
        for key in ("Control", "Command") if is_mac() else ("Control",):
            c.bind(f"<{key}-ButtonPress-1>", self._pan_pr)
            c.bind(f"<{key}-B1-Motion>", self._pan_mv)
            c.bind(f"<{key}-ButtonRelease-1>", self._pan_rl)
        c.bind("<ButtonPress-3>", self._rmb)
        bind_wheel(
            c.bind, self._scroll, lambda e, up: self._scroll(e, up / _TOUCHPAD_NOTCH)
        )
        c.bind("<Motion>", self._motion)
        c.bind(
            "<Configure>",
            lambda e: self._redraw(RedrawChannel.VIEW, reason="configure"),
        )
        c.bind("<Leave>", lambda e: self._coord_lbl.config(text="  —  "))
        self._bind_focus_tag()

    def _poll_images(self):
        self._image_poll_job = None
        lifecycle = self._lifecycle
        if lifecycle is not None and not lifecycle.accepting:
            return
        image_broker = self._image_broker
        if image_broker is None:
            return
        image_broker.drain()
        if image_broker.pending:
            self._image_poll_job = self.cv.after(16, self._poll_images)

    def _start_image_poll(self):
        lifecycle = self._lifecycle
        image_broker = self._image_broker
        if (
            (lifecycle is None or lifecycle.accepting)
            and self._image_poll_job is None
            and image_broker is not None
            and image_broker.pending
        ):
            self._image_poll_job = self.cv.after(16, self._poll_images)

    def _invalidate_canvas_images(self):
        image_broker = self._image_broker
        if image_broker is not None:
            image_broker.clear()

    def _invalidate_canvas_sprites(self, names: Collection[str]) -> None:
        """Make visible cards re-request icons whose sprite was just rewritten.

        Runs once per write, not per frame: clearing ``draw_key`` is what lets
        the next frame past ``_draw_focus``'s state-key exit to the broker. The
        fresh request carries the catalog's new stamp and generation, so the
        broker also discards any older in-flight decode.
        """
        if not names:
            return
        image_broker = self._image_broker
        if image_broker is not None:
            catalog = self.index.graphics_catalog
            image_broker.evict_paths(
                [
                    catalog.path_for(asset)
                    for asset in map(catalog.resolve, names)
                    if asset is not None
                ]
            )
        stale = False
        for focus_id, bundle in self._focus_bundles.items():
            focus = self.focuses.get(focus_id)
            if (
                bundle.lod == "full"
                and focus is not None
                and getattr(focus, "gfx", "") in names
            ):
                bundle.draw_key = None
                stale = True
        if stale:
            self._redraw(RedrawChannel.VIEW, reason="sprite-written")

    def _on_broker_dropped(self, owners: Collection[Hashable]) -> None:
        """Invalidate dropped requests on the owner thread, not on every frame."""
        stale = False
        for owner in owners:
            if not (
                isinstance(owner, tuple) and len(owner) == 2 and owner[0] == "canvas"
            ):
                continue
            bundle = self._focus_bundles.get(owner[1])
            if bundle is not None and bundle.lod == "full":
                bundle.draw_key = None
                stale = True
        if stale:
            self._redraw(RedrawChannel.VIEW, reason="image-dropped")

    def _close_canvas_tasks(self):
        for handle in (self._image_poll_job, self._redraw_job, self._lines_job):
            if handle is None:
                continue
            try:
                self.cv.after_cancel(handle)
            except tk.TclError:
                pass
        self._image_poll_job = None
        self._redraw_job = None
        self._lines_job = None
        image_broker = self._image_broker
        if image_broker is not None:
            image_broker.close()

    def w2c(self, gx, gy):
        """HOI4 grid coords -> canvas pixel coords.
        xGridSize=96, yGridSize=130 (from hoi4modutilities contentbuilder.ts)
        """
        return (
            gx * XGRID * self.zoom + self.offset[0],
            gy * YGRID * self.zoom + self.offset[1],
        )

    def c2w(self, cx, cy):
        """Canvas pixel -> HOI4 grid integer coords (snapped)."""
        return round((cx - self.offset[0]) / (XGRID * self.zoom)), round(
            (cy - self.offset[1]) / (YGRID * self.zoom)
        )

    def _clear_interaction_state(self):
        """Drop multi-selection, drag and mutex picking tied to the old document.

        Called when a document is replaced, so focus IDs reused by the new
        tree cannot inherit a selection or pending relationship.
        """
        self._multi_sel.clear()
        self._drag = {}
        if self.mutex_mode or self.mutex_src is not None:
            self._end_mutex()

    def _reset_canvas_bounds(self):
        """Shrink the usable canvas back to the minimum CANVAS_MIN_SIZE square."""
        self.workspace.canvas_min = (0, 0)
        self.workspace.canvas_max = (self.CANVAS_MIN_SIZE - 1, self.CANVAS_MIN_SIZE - 1)

    def _ensure_canvas_contains(self, gx, gy):
        """Grow the canvas by CANVAS_EXPAND_STEP toward (gx, gy) until it fits.

        A focus placed on an edge cell (e.g. the last column) expands the canvas
        in that direction too, so there is always a frontier of empty cells
        ahead. Bounds only ever grow (never shrink), so editing near an edge
        keeps the room earlier placements created. Returns True if bounds changed.
        """
        step = self.CANVAS_EXPAND_STEP
        min_x, min_y = self.workspace.canvas_min
        max_x, max_y = self.workspace.canvas_max
        while gx <= min_x:
            min_x -= step
        while gx >= max_x:
            max_x += step
        while gy <= min_y:
            min_y -= step
        while gy >= max_y:
            max_y += step
        changed = (min_x, min_y) != self.workspace.canvas_min or (
            max_x,
            max_y,
        ) != self.workspace.canvas_max
        self.workspace.canvas_min = (min_x, min_y)
        self.workspace.canvas_max = (max_x, max_y)
        return changed

    def _focus_bounds(self):
        """(min_x, min_y, max_x, max_y) over every focus, or None if empty.

        Cached against the document identity and revision: a redraw on an
        unchanged document reuses the last answer instead of walking the whole focus
        dict again. A mapping with no ``revision`` (a plain dict in tests)
        just recomputes.
        """
        revision = getattr(self.focuses, "revision", None)
        focuses = self.focuses
        cached = self._focus_bounds_cache
        key = cached[0]
        if (
            revision is not None
            and key is not None
            and key[0] is focuses
            and key[1] == revision
        ):
            return cached[1]
        bounds = None
        for f in self.focuses.values():
            if bounds is None:
                bounds = [f.x, f.y, f.x, f.y]
                continue
            if f.x < bounds[0]:
                bounds[0] = f.x
            elif f.x > bounds[2]:
                bounds[2] = f.x
            if f.y < bounds[1]:
                bounds[1] = f.y
            elif f.y > bounds[3]:
                bounds[3] = f.y
        result = tuple(bounds) if bounds is not None else None
        self._focus_bounds_cache = ((focuses, revision), result)
        return result

    def _grow_canvas_to_focuses(self):
        """Expand bounds so every existing focus sits inside the usable canvas.

        Bounds only ever grow and each axis grows independently, so containing
        the corners of the focus bounding box contains every focus in it —
        no need to offer up all F positions one at a time.
        """
        bounds = self._focus_bounds()
        if bounds is None:
            return False
        min_x, min_y, max_x, max_y = bounds
        changed = self._ensure_canvas_contains(min_x, min_y)
        if self._ensure_canvas_contains(max_x, max_y):
            changed = True
        return changed

    def _draw_canvas_bounds(self):
        """Dim everything outside the usable canvas and outline its edge."""
        self.cv.delete("canvas_mask")
        W = max(1, self.cv.winfo_width())
        H = max(1, self.cv.winfo_height())
        min_x, min_y = self.workspace.canvas_min
        max_x, max_y = self.workspace.canvas_max
        x0, y0 = self.w2c(min_x - 0.5, min_y - 0.5)
        x1, y1 = self.w2c(max_x + 0.5, max_y + 0.5)
        outside = theme.BG_DEEP

        def _mask(a, b, c, d):
            if c > a and d > b:
                self.cv.create_rectangle(
                    a, b, c, d, fill=outside, outline="", tags="canvas_mask"
                )

        _mask(0, 0, x0, H)  # left
        _mask(x1, 0, W, H)  # right
        _mask(max(x0, 0), 0, min(x1, W), y0)  # top
        _mask(max(x0, 0), y1, min(x1, W), H)  # bottom
        self.cv.create_rectangle(
            x0, y0, x1, y1, outline=theme.BLUE, width=2, tags="canvas_mask"
        )
        self.cv.tag_lower("canvas_mask")
        if self.cv.find_withtag("grid"):
            self.cv.tag_lower("grid")

    def _visible_rect(self):
        """World-coord viewport rect (plus card margin), or None to cull nothing.

        Returns None only before the window has mapped (``winfo_width/height``
        report 1 pre-map). ``visible_world_rect`` guards a zero zoom itself, so
        that case still returns a rect.
        """
        W = self.cv.winfo_width()
        H = self.cv.winfo_height()
        if W <= 1 or H <= 1:
            return None
        margin = _CULL_MARGIN_BOXES * BOX * self.zoom
        return visible_world_rect(
            self.offset[0], self.offset[1], self.zoom, W, H, margin
        )

    def _canvas_item_exists(self, item):
        try:
            return bool(self.cv.type(item))
        except tk.TclError:
            return False

    def _validate_canvas_probe(self):
        """Recover pooled items after an external canvas deletion."""
        if self._canvas_item_exists(self._canvas_probe):
            return
        self.cv.delete("focus")
        self.cv.delete("line")
        self.cv.delete("grid")
        self._reclaim_focus_bundles(set())
        self._lines.clear()
        self._lines_used = 0
        self._lines_excess_frames = 0
        self._lines_key = None
        self._grid_pool = []
        self._grid_used = 0
        self._grid_key = None
        self._grid_item = None
        self._canvas_probe = self._create_canvas_probe()

    def _redraw(
        self,
        channels=RedrawChannel.VIEW | RedrawChannel.SCENE | RedrawChannel.FOCUS_LIST,
        *,
        reason="unspecified",
    ):
        """Schedule one frame and merge any additional dirty channels into it."""
        if channels & RedrawChannel.SCENE and self._lines_job is not None:
            self.cv.after_cancel(self._lines_job)
            self._lines_job = None
        if self._redraw_state.request(channels, reason) and not self._redraw_job:
            self._redraw_job = self.cv.after(16, self._do_redraw)

    def _do_redraw(self):
        self._redraw_job = None
        request = self._redraw_state.consume()
        self._render_frame(request.channels)

    def _render_frame(self, channels):
        self._validate_canvas_probe()
        self._rendering_frame = True
        try:
            max(1, self.cv.winfo_width())
            max(1, self.cv.winfo_height())
            self._scene_index.ensure(self.focuses, validate=DEBUG_VALIDATE)
            if channels & RedrawChannel.SCENE:
                self._grow_canvas_to_focuses()
            self._draw_grid()
            self._draw_canvas_bounds()
            self._draw_coord_labels()
            vis_rect = self._visible_rect()
            self._draw_lines(vis_rect)
            if vis_rect is None:
                visible_ids = list(self.focuses)
            else:
                visible_ids = self._scene_index.query_focus_ids(vis_rect)
            self._reclaim_focus_bundles(set(visible_ids))
            for focus_id in visible_ids:
                focus = self.focuses.get(focus_id)
                if focus is not None:
                    self._draw_focus(focus, vis_rect)
            if self._focus_line_stack_dirty:
                if self._lines and any(
                    bundle.lod == "full" for bundle in self._focus_bundles.values()
                ):
                    self.cv.tag_lower("focus_lbl", "line")
                self._focus_line_stack_dirty = False
            self._draw_cfp_markers()
            self._draw_canvas_legend()
            self._update_statusbar()
            if channels & RedrawChannel.FOCUS_LIST:
                self._update_focus_list_selection()
            self._draw_minimap()
            actions = getattr(self, "_focus_actions", None)
            if actions is not None:
                actions.reflow()
        finally:
            self._rendering_frame = False

    def _draw_lines_throttled(self):
        """Coalesce rapid line redraws (during a drag) to ~60fps.

        The dragged focus's box is moved directly via cv.move(); only the
        connection lines need rebuilding, so this avoids a full _redraw().
        """
        if self._lines_job:
            return
        self._lines_job = self.cv.after(16, self._do_draw_lines_throttled)

    def _do_draw_lines_throttled(self):
        self._lines_job = None
        drag = self._drag
        drag_id = drag.get("id") if drag and drag.get("moved") else None
        if drag_id is not None:
            # Single-focus geometry move (a drag): patch just that focus and its
            # edges instead of rebuilding the whole scene index every frame.
            self._scene_index.update_focus(self.focuses, drag_id)
        else:
            self._scene_index.ensure(self.focuses, validate=DEBUG_VALIDATE)
        self._draw_lines()

    def _redraw_now(
        self,
        channels=RedrawChannel.VIEW | RedrawChannel.SCENE,
        *,
        reason="immediate",
    ):
        """Immediate redraw for zoom/resize — skips throttle."""
        if self._redraw_job:
            self.cv.after_cancel(self._redraw_job)
            self._redraw_job = None
        if self._lines_job:
            self.cv.after_cancel(self._lines_job)
            self._lines_job = None
        self._redraw_state.request(channels, reason)
        request = self._redraw_state.consume()
        self._render_frame(request.channels)

    def _grid_line(self, index, x0, y0, x1, y1, fill):
        """Position pooled grid line *index*, creating it if the pool is short."""
        pool = self._grid_pool
        if index < len(pool):
            item = pool[index]
            self.cv.coords(item, x0, y0, x1, y1)
            self.cv.itemconfig(item, fill=fill, state="normal")
            return
        pool.append(self.cv.create_line(x0, y0, x1, y1, fill=fill, tags="grid"))

    def _hide_grid_surplus(self, used):
        """Hide the pooled lines this generation didn't need.

        Only the slots freed since the last generation are touched: lines left
        hidden by an earlier, smaller grid are already hidden and re-hiding
        them is a Tk call per line per frame for no visible effect.
        """
        pool = self._grid_pool
        for index in range(used, min(self._grid_used, len(pool))):
            self.cv.itemconfig(pool[index], state="hidden")
        self._grid_used = used

    def _draw_grid(self):
        """Draw the grid over the viewport (plus a margin) as canvas lines.

        Two things keep this off the per-frame budget. The lines are real
        canvas items tagged "grid", so panning is a pure ``cv.move`` and only
        zoom, resize or a bounds change regenerates them; and generation is
        clipped to the viewport instead of the whole canvas extent, so a
        zoomed-in view on a wide document emits the handful of lines actually
        on screen rather than one per row and column of the document. The
        items are pooled and re-coordinated (like ``_draw_lines``'s
        ``self._lines``) rather than deleted and recreated, since every zoom
        notch drives a synchronous regeneration.
        """
        # A `cv.delete("all")` elsewhere (new/clear document) takes the pooled
        # items with it; the ids left behind name nothing.
        if (
            not self._rendering_frame
            and self._grid_pool
            and not self.cv.type(self._grid_pool[0])
        ):
            self._grid_pool.clear()
            self._grid_used = 0
            self._grid_key = None

        W = max(1, self.cv.winfo_width())
        H = max(1, self.cv.winfo_height())
        z = self.zoom
        on = self._grid_on
        stepx = XGRID * z

        # Rebuild only when something visible actually changed.
        key = (
            on,
            round(z, 4),
            self.workspace.canvas_min,
            self.workspace.canvas_max,
            round(self.offset[0], 1),
            round(self.offset[1], 1),
            W,
            H,
        )
        if key == self._grid_key:
            return
        self._grid_key = key
        self._grid_item = None
        # Hide when toggled off or so dense the lines would smear together.
        if not on or stepx < 4:
            self._hide_grid_surplus(0)
            return

        minx, miny = self.workspace.canvas_min
        maxx, maxy = self.workspace.canvas_max
        stepy = YGRID * z
        # Cell boundaries sit at each g - 0.5, so boundary g maps to canvas
        # pixel g*step + offset - step/2. Invert that for the viewport edges,
        # widened by the pan margin, and clamp to the canvas bounds.
        if W <= 1 or H <= 1:
            # Not mapped yet (winfo_* report 1): there is no viewport to clip
            # to, so cover the extent. The <Configure> that follows the map
            # redraws with real dimensions.
            gx0, gx1, gy0, gy1 = minx, maxx + 1, miny, maxy + 1
        else:
            margin_x = _GRID_MARGIN_SCREENS * W
            margin_y = _GRID_MARGIN_SCREENS * H
            gx0 = max(minx, math.floor((-margin_x - self.offset[0]) / stepx + 0.5))
            gx1 = min(
                maxx + 1, math.ceil((W + margin_x - self.offset[0]) / stepx + 0.5)
            )
            gy0 = max(miny, math.floor((-margin_y - self.offset[1]) / stepy + 0.5))
            gy1 = min(
                maxy + 1, math.ceil((H + margin_y - self.offset[1]) / stepy + 0.5)
            )
        if gx0 > gx1 or gy0 > gy1:
            self._hide_grid_surplus(0)
            return

        x0 = gx0 * XGRID * z + self.offset[0] - stepx / 2
        x1 = gx1 * XGRID * z + self.offset[0] - stepx / 2
        y0 = gy0 * YGRID * z + self.offset[1] - stepy / 2
        y1 = gy1 * YGRID * z + self.offset[1] - stepy / 2
        minor = theme.GRID_MINOR  # subtle cell line
        major = theme.GRID_MAJOR  # brighter line every other column/row

        used = 0
        # Vertical cell boundaries (a boundary sits at each gx - 0.5).
        for gx in range(gx0, gx1 + 1):
            px = gx * XGRID * z + self.offset[0] - stepx / 2
            self._grid_line(used, px, y0, px, y1, major if gx % 2 == 0 else minor)
            used += 1
        # Horizontal cell boundaries.
        for gy in range(gy0, gy1 + 1):
            py = gy * YGRID * z + self.offset[1] - stepy / 2
            self._grid_line(used, x0, py, x1, py, major if gy % 2 == 0 else minor)
            used += 1
        self._hide_grid_surplus(used)
        self.cv.tag_lower("grid")

    def _draw_coord_labels(self):
        """Draw HOI4 x/y grid numbers along top and left so exact position is clear."""
        pools = self._coord_label_pools
        styles = self._coord_label_styles
        used_before = self._coord_label_used
        # Recover if another canvas user cleared all items without resetting our
        # retained ids. One sentinel probe is enough for the usual delete-all.
        first_pool = next((pool for pool in pools.values() if pool), None)
        if first_pool and not self._canvas_item_exists(first_pool[0]):
            pools = {"rectangle": [], "text": [], "line": []}
            styles = {"rectangle": [], "text": [], "line": []}
            used_before = {"rectangle": 0, "text": 0, "line": 0}
            self._coord_label_key = None
        self._coord_label_pools = pools
        self._coord_label_styles = styles
        self._coord_label_used = used_before

        W = max(1, self.cv.winfo_width())
        H = max(1, self.cv.winfo_height())
        stepx = XGRID * self.zoom
        stepy = YGRID * self.zoom
        step = min(stepx, stepy)  # use smaller axis for density checks
        key = (W, H, self.zoom, tuple(self.offset))
        if key == self._coord_label_key:
            return

        used: dict[str, int] = {"rectangle": 0, "text": 0, "line": 0}
        created = False

        def draw(kind, *coords, **options):
            nonlocal created
            index = used[kind]
            pool = pools[kind]
            style_pool = styles[kind]
            if index < len(pool):
                item = pool[index]
                self.cv.coords(item, *coords)
                if index >= used_before[kind] or style_pool[index] != options:
                    self.cv.itemconfig(item, state="normal", **options)
                    style_pool[index] = options
            else:
                create = getattr(self.cv, f"create_{kind}")
                item = create(*coords, tags="coord_lbl", state="normal", **options)
                pool.append(item)
                style_pool.append(options)
                created = True
                if kind == "rectangle" and index < len(pools["text"]):
                    # Pool growth can reuse the old origin text for an axis
                    # label. Its new chip must stay below that retained text.
                    self.cv.tag_raise(pools["text"][index], item)
            used[kind] += 1

        if step >= 16:
            # Label every unit when zoomed in, every 2 when small
            interval = 1 if step >= 80 else 2
            fsz = max(7, min(10, int(step * 0.075)))
            font = (theme.MONO_FONT, fsz, "bold")

            # ── X axis labels (top row) ──────────────────────────
            world_left = -self.offset[0] / stepx
            gx = int(world_left) - 1
            cx = gx * stepx + self.offset[0]
            while cx < W + step:
                if gx % interval == 0:
                    col = theme.RULER_A if gx % 2 == 0 else theme.RULER_B
                    draw(
                        "rectangle",
                        cx - fsz,
                        1,
                        cx + fsz,
                        fsz * 2 + 2,
                        fill=theme.RULER_BG,
                        outline="",
                    )
                    draw(
                        "text",
                        cx,
                        fsz + 1,
                        text=str(gx),
                        fill=col,
                        font=font,
                        anchor="center",
                    )
                cx += stepx
                gx += 1

            # ── Y axis labels (left column) ──────────────────────
            world_top = -self.offset[1] / stepy
            gy = int(world_top) - 1
            cy = gy * stepy + self.offset[1]
            while cy < H + step:
                if gy % interval == 0:
                    col = theme.RULER_A if gy % 2 == 0 else theme.RULER_B
                    lbl = str(gy)
                    w = fsz * len(lbl)
                    draw(
                        "rectangle",
                        1,
                        cy - fsz,
                        w + 6,
                        cy + fsz,
                        fill=theme.RULER_BG,
                        outline="",
                    )
                    draw(
                        "text",
                        w // 2 + 3,
                        cy,
                        text=lbl,
                        fill=col,
                        font=font,
                        anchor="center",
                    )
                cy += stepy
                gy += 1

            # ── (0,0) origin marker — bright cross so you always know the anchor ──
            ox, oy = self.w2c(0, 0)
            ms = max(6, int(12 * self.zoom))  # marker size
            draw("line", ox - ms, oy, ox + ms, oy, fill=theme.RULER_ORIGIN, width=2)
            draw("line", ox, oy - ms, ox, oy + ms, fill=theme.RULER_ORIGIN, width=2)
            draw(
                "text",
                ox + ms + 3,
                oy - ms - 3,
                text="(0,0)",
                fill=theme.RULER_ORIGIN,
                font=(theme.MONO_FONT, 8, "bold"),
                anchor="sw",
            )

        for kind, pool in pools.items():
            for item in pool[used[kind] : used_before[kind]]:
                self.cv.itemconfig(item, state="hidden")
        self._coord_label_used = used
        self._coord_label_key = key

        # New items must fit the established overlay layer: above the grid and
        # below focus cards. Existing pooled items retain their stack position.
        if created and any(used.values()):
            if self.cv.find_withtag("grid"):
                try:
                    self.cv.tag_raise("coord_lbl", "grid")
                except tk.TclError:
                    pass
            if self.cv.find_withtag("focus"):
                try:
                    self.cv.tag_lower("coord_lbl", "focus")
                except tk.TclError:
                    pass

    def _trim_line_pool(self, need):
        """Delete surplus hidden link items once the excess has lasted.

        A zoomed-out frame on a big tree grows the pool to two items per
        edge; zooming back in only hides them. The pool keeps headroom for
        twice the current need, so small pans and zooms never create or
        delete items, and drops the rest after a sustained run of frames.
        """
        keep = max(_LINE_POOL_FLOOR, 2 * need)
        if len(self._lines) <= keep:
            self._lines_excess_frames = 0
            return
        self._lines_excess_frames += 1
        if self._lines_excess_frames < _LINE_POOL_TRIM_FRAMES:
            return
        self.cv.delete(*self._lines[keep:])
        del self._lines[keep:]
        self._lines_excess_frames = 0

    def _draw_lines(self, vis_rect=None):
        """Draw edges: solid blue elbow+arrow for prereqs; dashed orange for mutex."""
        if not self._rendering_frame:
            self._validate_canvas_probe()
        self._scene_index.ensure(self.focuses, validate=False)
        cv = self.cv
        if vis_rect is None:
            vis_rect = self._visible_rect()
        key = (
            self.zoom,
            self.offset[0],
            self.offset[1],
            self._scene_index.revision,
            vis_rect,
        )
        if key == self._lines_key:
            return
        half = BOX * self.zoom / 2
        lw = max(1, int(2.0 * self.zoom))  # line width scales with zoom
        asz = max(4, int(10 * self.zoom))  # arrowhead half-width
        aht = max(5, int(14 * self.zoom))  # arrowhead height

        indexed_edges = (
            self._scene_index.query_edges(vis_rect)
            if vis_rect is not None
            else self._scene_index.all_edges()
        )
        edges = [
            (edge.kind, edge.source_id, edge.target_id, edge.cross_tree)
            for edge in indexed_edges
            if vis_rect is None
            or edge_visible(
                self.focuses[edge.source_id].x,
                self.focuses[edge.source_id].y,
                self.focuses[edge.target_id].x,
                self.focuses[edge.target_id].y,
                vis_rect,
            )
        ]

        need = len(edges) * 2  # 1 line + 1 arrowhead polygon per edge
        while len(self._lines) < need:
            ln = cv.create_line(0, 0, 0, 0, fill=theme.PREREQ_COL, width=2, tags="line")
            ar = cv.create_polygon(
                0, 0, 0, 0, 0, 0, fill=theme.PREREQ_COL, outline="", tags="line"
            )
            self._lines += [ln, ar]

        for idx, (etype, aid, bid, cross) in enumerate(edges):
            ln, ar = self._lines[idx * 2], self._lines[idx * 2 + 1]
            a = self.focuses[aid]
            b = self.focuses[bid]
            ax, ay = self.w2c(a.x, a.y)
            bx, by = self.w2c(b.x, b.y)

            if etype == "arr":
                # Elbow connector: bottom of parent → midpoint → top of child
                x0, y0 = ax, ay + half
                x1, y1 = bx, by - half
                mid_y = (y0 + y1) / 2
                cv.coords(ln, x0, y0, x0, mid_y, x1, mid_y, x1, y1)
                # Solid filled triangle arrowhead pointing down into child
                cv.coords(ar, x1, y1, x1 - asz, y1 - aht, x1 + asz, y1 - aht)
                # Cross-tree prereqs: dimmer color + dashed line
                arr_col = theme.TEXT_MUTED if cross else theme.PREREQ_COL
                arr_dash = (
                    (max(4, int(6 * self.zoom)), max(3, int(4 * self.zoom)))
                    if cross
                    else ()
                )
                cv.itemconfig(ln, fill=arr_col, width=lw, dash=arr_dash, state="normal")
                cv.itemconfig(ar, fill=arr_col, outline=arr_col, state="normal")
            else:
                # Mutex: dashed orange diagonal between the two focuses
                cv.coords(ln, ax, ay, bx, by)
                cv.coords(ar, bx, by, bx, by, bx, by)  # degenerate = invisible
                dl = max(4, int(9 * self.zoom))
                cv.itemconfig(
                    ln,
                    fill=theme.MUTEX_COL,
                    width=max(1, lw - 1),
                    dash=(dl, dl),
                    state="normal",
                )
                cv.itemconfig(ar, state="hidden")

        # Only re-hide the slots this frame freed. The pool grows to the
        # high-water edge count — one zoomed-out frame on a big tree can leave
        # tens of thousands of items in it — and everything past the previous
        # frame's mark is already hidden, so walking to len(self._lines) is a
        # Tk call per surplus item per frame for no visible effect. A
        # `self._lines.clear()` elsewhere follows deletion of the matching
        # canvas items and shrinks the pool, hence the clamp.
        pool_size = len(self._lines)
        previous_used = min(self._lines_used, pool_size)
        for idx in range(need, previous_used):
            cv.itemconfig(self._lines[idx], state="hidden")
        self._lines_used = need
        self._trim_line_pool(need)

        if self._lines:
            self._focus_line_stack_dirty = True
            cv.tag_lower("line")
            # Guard: grid may have no items (low zoom / toggled off).
            if cv.find_withtag("grid"):
                cv.tag_lower("grid")
            # Labels sit below lines so arrows always draw on top of text.
            # During a frame, defer this until after newly created labels exist.
            if not self._rendering_frame and cv.find_withtag("focus_lbl"):
                cv.tag_lower("focus_lbl", "line")
                self._focus_line_stack_dirty = False
        self._lines_key = key

    def _delete_focus_bundle(self, focus_id):
        bundle = self._focus_bundles.pop(focus_id, None)
        if bundle is not None:
            if bundle.items:
                self.cv.delete(*bundle.items)
        image_broker = self._image_broker
        if image_broker is not None:
            image_broker.release(("canvas", focus_id))

    def _reclaim_focus_bundles(self, visible_ids):
        for focus_id in self._focus_bundles.keys() - visible_ids:
            self._delete_focus_bundle(focus_id)

    def _bind_focus_tag(self):
        """Bind focus-card input once on the shared "focus" tag.

        Per-item bindings registered a Python command per item and event, and
        releasing them on cull was quadratic in the number of live commands.
        """

        def on_focus(handler, *, with_event=True):
            def dispatch(e):
                fid = self._current_focus_id()
                if fid is None:
                    return None
                return handler(fid, e) if with_event else handler(fid)

            return dispatch

        cv = self.cv
        cv.tag_bind("focus", "<ButtonPress-1>", on_focus(self._foc_pr))
        cv.tag_bind("focus", "<B1-Motion>", on_focus(self._foc_mv))
        cv.tag_bind(
            "focus", "<ButtonRelease-1>", on_focus(self._foc_rl, with_event=False)
        )
        cv.tag_bind("focus", "<Enter>", on_focus(self._foc_en, with_event=False))
        cv.tag_bind(
            "focus",
            "<Leave>",
            lambda e: self._hint(
                tr(
                    "hint.canvas_controls",
                    "Right-click canvas to place a focus  -  Ctrl+drag to pan  -  "
                    "Scroll to zoom",
                )
            ),
        )

    def _current_focus_id(self):
        """Id of the focus owning Tk's current canvas item, or None."""
        for tag in self.cv.gettags("current"):
            if len(tag) > 1 and tag[0] == "F" and tag[1:].isdigit():
                fid = int(tag[1:])
                if fid in self.focuses:
                    return fid
        return None

    def _draw_focus(self, f, vis_rect=None):
        """Create once; skip update if state unchanged for near-zero idle cost."""
        if not self._rendering_frame:
            self._validate_canvas_probe()
        if vis_rect is None:
            vis_rect = self._visible_rect()
        cx, cy = self.w2c(f.x, f.y)

        if vis_rect is not None and not focus_visible(f.x, f.y, vis_rect):
            self._delete_focus_bundle(f.id)
            return

        bundle = self._focus_bundles.get(f.id)
        lod = "compact" if self.zoom < _FOCUS_LOD_ZOOM else "full"
        if bundle is not None and bundle.lod != lod:
            self._delete_focus_bundle(f.id)
            bundle = None
        z = self.zoom
        _ = XGRID * z  # horizontal slot width, keeps import used
        box = BOX * z
        h = box / 2
        sd = max(1, int(2 * z))
        mp = max(1, int(2 * z))
        cs = max(1, int(2.0 * z))
        ico_size = max(5, int(h * 1.0))
        lbl_size = max(5, int(6 * z))
        # Label sits just below the focus box
        lbl_y = cy + h + max(3, int(4 * z))

        sel = bool(self.selected and self.selected.id == f.id)
        msel = f.id in self._multi_sel
        mut = bool(self.mutex_mode and self.mutex_src and self.mutex_src.id == f.id)

        # Tree-specific border color and badge
        tree_idx = getattr(f, "tree_idx", 0)
        badge_txt, tree_col = self._get_tree_badge(tree_idx)
        base_border = tree_col if tree_idx > 0 else theme.FC_BORDER
        border_col = (
            theme.FC_SEL_BD
            if sel
            else (theme.CYAN if msel else (theme.ORANGE if mut else base_border))
        )
        fill_col = theme.FC_SEL if sel else (theme.CYAN_BG if msel else theme.FC_BG)
        bw = 3 if sel else (2 if msel else 1)
        # validation overlay: error red, warning amber when not selected
        val_sev = self._validation_worst.get(f.id)
        if val_sev and not sel and not msel and not mut:
            if val_sev == "error":
                border_col = theme.RED
                bw = max(bw, 2)
            elif val_sev == "warning":
                border_col = theme.AMBER

        if lod == "compact":
            state_key: _DrawKey = (
                round(cx, 1),
                round(cy, 1),
                round(h, 1),
                border_col,
                fill_col,
                bw,
                val_sev,
            )
            if bundle is not None and bundle.draw_key == state_key:
                return
            tag = "F" + str(f.id)
            if bundle is None:
                shadow = self.cv.create_rectangle(
                    0, 0, 1, 1, outline="", fill=theme.BG_DEEP, tags=("focus", tag)
                )
                box_rect = self.cv.create_rectangle(
                    0, 0, 1, 1, outline=border_col, fill=fill_col, tags=("focus", tag)
                )
                center = self.cv.create_rectangle(
                    0, 0, 1, 1, outline="", fill=border_col, tags=("focus", tag)
                )
                bundle = FocusCanvasBundle((shadow, box_rect, center), lod)
                self._focus_bundles[f.id] = bundle
            shadow, box_rect, center = bundle.items
            dot = max(1, int(3 * z))
            self.cv.coords(shadow, cx - h + sd, cy - h + sd, cx + h + sd, cy + h + sd)
            self.cv.coords(box_rect, cx - h, cy - h, cx + h, cy + h)
            self.cv.coords(center, cx - dot, cy - dot, cx + dot, cy + dot)
            self.cv.itemconfig(box_rect, outline=border_col, fill=fill_col, width=bw)
            self.cv.itemconfig(center, fill=border_col)
            bundle.draw_key = state_key
            image_broker = self._image_broker
            if image_broker is not None:
                image_broker.release(("canvas", f.id))
            return

        display_name = (getattr(f, "loc_name", "") or "").strip() or f.name
        if z >= 1.2:
            label_text = display_name
        elif z >= 0.8:
            label_text = display_name[:13] + ("..." if len(display_name) > 13 else "")
        elif z >= 0.5:
            label_text = display_name[:8] + ("..." if len(display_name) > 8 else "")
        elif z >= 0.3:
            label_text = display_name[:5] + ("..." if len(display_name) > 5 else "")
        else:
            label_text = ""

        has_offsets = bool(getattr(f, "offsets", []))
        # val_sev already fetched before LOD branch; reuse for full path
        # Fast-exit: skip if nothing changed since last draw
        state_key = (
            round(cx, 1),
            round(cy, 1),
            round(h, 1),
            sel,
            msel,
            mut,
            label_text,
            ico_size,
            lbl_size,
            f.icon,
            getattr(f, "gfx", ""),
            tree_idx,
            has_offsets,
            val_sev,
        )
        if bundle is not None and bundle.draw_key == state_key:
            return

        tag = "F" + str(f.id)
        cv = self.cv

        if bundle is None:
            # Create all items exactly once, bind events once
            shadow = cv.create_rectangle(
                0, 0, 1, 1, outline="", fill=theme.BG_DEEP, tags=("focus", tag)
            )
            mat = cv.create_rectangle(
                0,
                0,
                1,
                1,
                outline=theme.FC_BORDER,
                fill=theme.BG_CARD,
                tags=("focus", tag),
            )
            box_rect = cv.create_rectangle(
                0, 0, 1, 1, outline=border_col, fill=fill_col, tags=("focus", tag)
            )
            rv0 = cv.create_rectangle(
                0, 0, 1, 1, fill=border_col, outline="", tags=("focus", tag)
            )
            rv1 = cv.create_rectangle(
                0, 0, 1, 1, fill=border_col, outline="", tags=("focus", tag)
            )
            rv2 = cv.create_rectangle(
                0, 0, 1, 1, fill=border_col, outline="", tags=("focus", tag)
            )
            rv3 = cv.create_rectangle(
                0, 0, 1, 1, fill=border_col, outline="", tags=("focus", tag)
            )
            glow = cv.create_rectangle(
                0,
                0,
                1,
                1,
                outline=theme.FC_SEL_BD,
                fill="",
                width=2,
                tags=("focus", tag),
            )
            ico = cv.create_text(
                0,
                0,
                text=f.icon,
                font=("TkDefaultFont", ico_size),
                fill=theme.TEXT,
                tags=("focus", tag),
            )
            img_item = cv.create_image(0, 0, anchor="center", tags=("focus", tag))
            lbl_bg = cv.create_rectangle(
                0,
                0,
                1,
                1,
                fill=theme.HEADER_BG,
                outline="",
                stipple="gray50",
                tags=("focus", "focus_lbl", tag),
            )
            lbl = cv.create_text(
                0,
                0,
                text=label_text,
                font=(theme.UI_FONT, lbl_size),
                fill=theme.TEXT,
                anchor="n",
                tags=("focus", "focus_lbl", tag),
            )
            badge = cv.create_text(
                0,
                0,
                text="",
                font=(theme.UI_FONT, max(5, int(5 * z)), "bold"),
                fill=theme.SHADOW,
                tags=("focus", tag),
            )
            off_ind = cv.create_text(
                0,
                0,
                text="",
                font=(theme.UI_FONT, max(4, int(4 * z)), "bold"),
                fill=theme.CYAN,
                tags=("focus", tag),
            )
            items = (
                shadow,
                mat,
                box_rect,
                rv0,
                rv1,
                rv2,
                rv3,
                glow,
                ico,
                img_item,
                lbl_bg,
                lbl,
                badge,
                off_ind,
            )
            bundle = FocusCanvasBundle(items, lod)
            self._focus_bundles[f.id] = bundle
            self._focus_line_stack_dirty = True
        bundle.draw_key = state_key

        (
            shadow,
            mat,
            box_rect,
            rv0,
            rv1,
            rv2,
            rv3,
            glow,
            ico,
            img_item,
            lbl_bg,
            lbl,
            badge,
            off_ind,
        ) = bundle.items

        # Update positions (cheap coords calls, no create/delete)
        cv.coords(shadow, cx - h + sd, cy - h + sd, cx + h + sd, cy + h + sd)
        cv.coords(mat, cx - h - mp, cy - h - mp, cx + h + mp, cy + h + mp)
        cv.coords(box_rect, cx - h, cy - h, cx + h, cy + h)
        for rv, (dx, dy) in zip(
            (rv0, rv1, rv2, rv3), ((-1, -1), (1, -1), (-1, 1), (1, 1)), strict=True
        ):
            cv.coords(
                rv,
                cx + dx * h - cs,
                cy + dy * h - cs,
                cx + dx * h + cs,
                cy + dy * h + cs,
            )
        cv.coords(glow, cx - h - 4, cy - h - 4, cx + h + 4, cy + h + 4)
        cv.coords(ico, cx, cy)
        cv.coords(img_item, cx, cy)
        # Label shading background — sized to fit text with small padding
        lbl_pad = max(2, int(lbl_size * 0.6))
        lbl_half = max(20, int(len(label_text) * lbl_size * 0.34))
        cv.coords(
            lbl_bg,
            cx - lbl_half,
            lbl_y - lbl_pad,
            cx + lbl_half,
            lbl_y + lbl_size + lbl_pad,
        )
        cv.coords(lbl, cx, lbl_y)
        # Badge in top-left corner of focus box
        badge_sz = max(5, int(5 * z))
        cv.coords(badge, cx - h + badge_sz, cy - h + badge_sz)

        # Update appearance (cheap itemconfig calls)
        cv.itemconfig(box_rect, outline=border_col, fill=fill_col, width=bw)
        for rv in (rv0, rv1, rv2, rv3):
            cv.itemconfig(rv, fill=border_col)
        cv.itemconfig(glow, state="normal" if sel else "hidden")
        # Use mod GFX image — fixed 64px tile, cached once, no per-zoom resize
        gfx_name = getattr(f, "gfx", "")
        mod_img = None
        image_broker = self._image_broker
        if image_broker is not None and self.index.loaded and gfx_name:
            asset = self.index.graphics_catalog.resolve(gfx_name)
            if asset is not None:
                path = self.index.graphics_catalog.path_for(asset)
                lifecycle = self._lifecycle
                document_token = (
                    lifecycle.token("document") if lifecycle is not None else None
                )

                def image_ready(
                    image, fid=f.id, expected_gfx=gfx_name, icon_size=ico_size
                ):
                    if (
                        lifecycle is not None
                        and document_token is not None
                        and not lifecycle.is_current(document_token)
                    ):
                        return
                    current = self.focuses.get(fid)
                    current_bundle = self._focus_bundles.get(fid)
                    if (
                        current is None
                        or getattr(current, "gfx", "") != expected_gfx
                        or current_bundle is None
                        or current_bundle.lod != "full"
                    ):
                        return
                    current_icon_item = current_bundle.items[8]
                    current_image_item = current_bundle.items[9]
                    if image is None:
                        # Let go of the image before the last reference does,
                        # or Tk deletes an image the item still names (#571).
                        self.cv.itemconfig(current_image_item, image="", state="hidden")
                        current_bundle.image = None
                        self.cv.itemconfig(
                            current_icon_item,
                            state="normal",
                            text=current.icon,
                            font=("TkDefaultFont", icon_size),
                            fill=theme.TEXT,
                        )
                    else:
                        current_bundle.image = image
                        self.cv.itemconfig(current_icon_item, state="hidden")
                        self.cv.itemconfig(
                            current_image_item, image=image, state="normal"
                        )

                mod_img = image_broker.request(
                    asset,
                    path,
                    owner=("canvas", f.id),
                    callback=image_ready,
                )
                self._start_image_poll()
            else:
                image_broker.release(("canvas", f.id))
        elif image_broker is not None:
            image_broker.release(("canvas", f.id))
        if mod_img:
            bundle.image = mod_img
            cv.itemconfig(ico, state="hidden")
            cv.itemconfig(img_item, image=mod_img, state="normal")
        else:
            # Let go of the image before the last reference does (#571).
            cv.itemconfig(img_item, image="", state="hidden")
            bundle.image = None
            cv.itemconfig(
                ico,
                state="normal",
                text=f.icon,
                font=("TkDefaultFont", ico_size),
                fill=theme.TEXT,
            )
        cv.itemconfig(lbl_bg, state="normal" if label_text else "hidden")
        cv.itemconfig(
            lbl,
            text=label_text,
            font=(theme.UI_FONT, lbl_size),
            fill=theme.TEXT,
            width=0,
            anchor="n",
            state="normal" if label_text else "hidden",
        )
        # Tree badge (shown only for extra-tree focuses at sufficient zoom)
        if badge_txt and z >= 0.4:
            cv.itemconfig(
                badge,
                text=badge_txt,
                font=(theme.UI_FONT, badge_sz, "bold"),
                fill=tree_col,
                state="normal",
            )
        else:
            cv.itemconfig(badge, state="hidden")
        # Offset indicator — cyan ⊕ in bottom-right corner when focus has offset blocks
        off_sz = max(4, int(4 * z))
        cv.coords(off_ind, cx + h - off_sz, cy + h - off_sz)
        if has_offsets and z >= 0.3:
            cv.itemconfig(
                off_ind,
                text="⊕",
                font=(theme.UI_FONT, off_sz, "bold"),
                fill=theme.CYAN,
                state="normal",
            )
        else:
            cv.itemconfig(off_ind, state="hidden")

    def _focus_id_at(self, x, y):
        """Return the id of the topmost focus under a canvas pixel, or None.

        Scans by tag rather than relying on Tk's "current item", so an overlay
        such as the mutex rubber-band line never blocks the hit.
        """
        for item in reversed(self.cv.find_overlapping(x - 2, y - 2, x + 2, y + 2)):
            for tag in self.cv.gettags(item):
                if len(tag) > 1 and tag[0] == "F" and tag[1:].isdigit():
                    fid = int(tag[1:])
                    if fid in self.focuses:
                        return fid
        return None

    def _lmb_dn(self, e):
        if _spotlight_blocks_input(self):
            return "break"
        self.cv.focus_set()
        actions = getattr(self, "_focus_actions", None)
        if actions is not None:
            actions.dismiss()
        if self.mutex_mode:
            tid = self._focus_id_at(e.x, e.y)
            if tid is not None:
                src = self.mutex_src
                if src and tid != src.id:
                    self._make_mutex(src, self.focuses[tid])
                self._end_mutex()
            return None
        hits = self.cv.find_overlapping(e.x - 2, e.y - 2, e.x + 2, e.y + 2)
        if not any("focus" in self.cv.gettags(i) for i in hits):
            self._deselect()
        return None

    def _lmb_mv(self, e):
        pass

    def _lmb_up(self, e):
        pass

    def _pan_pr(self, e):
        if _spotlight_blocks_input(self):
            return "break"
        actions = getattr(self, "_focus_actions", None)
        if actions is not None:
            actions.dismiss()
        self._pan_start = (e.x, e.y)
        self.cv.config(cursor="sizing")
        return None

    def _pan_mv(self, e):
        if _spotlight_blocks_input(self):
            return "break"
        if not self._pan_start:
            return None
        dx = e.x - self._pan_start[0]
        dy = e.y - self._pan_start[1]
        self.offset[0] += dx
        self.offset[1] += dy
        self._pan_start = (e.x, e.y)
        # Pure translate of every world item — no rebuilds, so the pan stays
        # buttery even with a big tree. Grid/focus/line items just slide.
        self.cv.move("grid", dx, dy)
        self.cv.move("focus", dx, dy)
        self.cv.move("line", dx, dy)
        self.cv.move("templine", dx, dy)
        self.cv.move("cfp_marker", dx, dy)
        # The dim mask and coordinate ruler are screen-anchored; a redraw of just
        # these two is cheap (a handful of items) and keeps them crisp.
        self._draw_canvas_bounds()
        self._draw_coord_labels()
        return None

    def _pan_rl(self, e):
        if _spotlight_blocks_input(self):
            return "break"
        self._pan_start = None
        self.cv.config(cursor="fleur")
        # One clean redraw on release snaps everything to exact positions.
        self._redraw_now(RedrawChannel.VIEW, reason="pan-release")
        return None

    def _scroll(self, e, notches):
        """Zoom in at the pointer for *notches* of the wheel up, or out for down."""
        if _spotlight_blocks_input(self):
            return "break"
        f = (1.1 if notches > 0 else 1 / 0.9) ** notches
        old = self.zoom
        self.zoom = max(MIN_ZOOM, min(4.0, self.zoom * f))
        if self.zoom == old:
            return None
        self.offset[0] = e.x - (e.x - self.offset[0]) * (self.zoom / old)
        self.offset[1] = e.y - (e.y - self.offset[1]) * (self.zoom / old)
        # Preserve every pointer-anchored transform; render the latest view once.
        self._redraw(RedrawChannel.VIEW, reason="wheel")
        return None

    def _rmb(self, e):
        if _spotlight_blocks_input(self):
            return "break"
        actions = getattr(self, "_focus_actions", None)
        if actions is not None:
            actions.dismiss()
        hits = self.cv.find_overlapping(e.x - 2, e.y - 2, e.x + 2, e.y + 2)
        if any("focus" in self.cv.gettags(i) for i in hits):
            return None
        gx, gy = self.c2w(e.x, e.y)
        if not self.focuses.position_free(gx, gy):
            return None
        self._new_focus_at(gx, gy)
        return None

    def _motion(self, e):
        if _spotlight_blocks_input(self):
            return "break"
        if not self._drag:
            gx, gy = self.c2w(e.x, e.y)
            self._coord_lbl.config(text=f"  x={gx}  y={gy}  ")
        if self._temp_line and self.mutex_mode:
            # Only mutex still uses drag-line visuals
            src = self.mutex_src
            if src:
                cx, cy = self.w2c(src.x, src.y)
                # Snap the free end to the center of the focus under the cursor
                # so the target is obvious before clicking.
                tid = self._focus_id_at(e.x, e.y)
                if tid is not None and tid != src.id:
                    tx, ty = self.w2c(self.focuses[tid].x, self.focuses[tid].y)
                else:
                    tx, ty = e.x, e.y
                self.cv.coords(self._temp_line, cx, cy, tx, ty)
        return None

    def _foc_pr(self, fid, e):
        if _spotlight_blocks_input(self):
            return "break"
        self.cv.focus_set()
        actions = getattr(self, "_focus_actions", None)
        if actions is not None:
            actions.dismiss()
        if self.mutex_mode:
            # Completion is handled at the canvas level (_lmb_dn); swallow the
            # click here so it never starts a drag or selection.
            return None
        f = self.focuses[fid]
        # Ctrl+click = toggle multi-select
        if self._multisel_mode or ctrl_held(e.state):
            if fid in self._multi_sel:
                self._multi_sel.discard(fid)
            else:
                self._multi_sel.add(fid)
            self._redraw()
            return None
        self._drag = {
            "id": fid,
            "sx": f.x,
            "sy": f.y,
            "cx": e.x,
            "cy": e.y,
            "moved": False,
            "undo_pushed": False,
            "last_snap": (f.x, f.y),
            # Other focuses don't move during a drag, so snapshot occupied
            # cells once for O(1) collision checks per motion event. The one where
            # the drag begins is always free, even if another focus is there too.
            "occupied": {
                cell
                for cell, ids in self.focuses.occupied_positions.items()
                if cell != (f.x, f.y) and any(occupant != fid for occupant in ids)
            },
        }
        if self._select(f) is False:
            self._drag = {}
        return None

    def _foc_mv(self, fid, e):
        if _spotlight_blocks_input(self):
            return "break"
        d = self._drag
        if not d or d.get("id") != fid or self.mutex_mode:
            return None
        dx = e.x - d["cx"]
        dy = e.y - d["cy"]
        if abs(dx) > 4 or abs(dy) > 4:
            d["moved"] = True
        if not d["moved"]:
            return None
        f = self.focuses[fid]
        # By whole cells, so a focus between two of them keeps its decimals.
        ngx = grid_number(d["sx"] + round(dx / (XGRID * self.zoom)))
        ngy = grid_number(d["sy"] + round(dy / (YGRID * self.zoom)))
        if (ngx, ngy) == d["last_snap"]:
            return None
        if (ngx, ngy) in d.get("occupied", ()):
            return None
        if not d["undo_pushed"]:
            self._push_undo("move focus", touched_ids=(fid,))
            d["undo_pushed"] = True
        old_cx, old_cy = self.w2c(f.x, f.y)
        self.focuses.move(fid, ngx, ngy, allow_occupied=True)
        new_cx, new_cy = self.w2c(f.x, f.y)
        px, py = new_cx - old_cx, new_cy - old_cy
        bundle = self._focus_bundles.get(fid)
        for item in bundle.items if bundle is not None else ():
            self.cv.move(item, px, py)
        d["last_snap"] = (ngx, ngy)
        self._fv_x.set(str(ngx))
        self._fv_y.set(str(ngy))
        self._hint(
            tr(
                "hint.dragging",
                "Dragging {name}  →  x={x}  y={y}",
                name=self.focuses[fid].name,
                x=ngx,
                y=ngy,
            )
        )
        self._draw_lines_throttled()
        return None

    def _foc_rl(self, fid):
        drag = self._drag
        clicked = drag.get("id") == fid and not drag.get("moved")
        if drag.get("moved"):
            self._redraw()  # final clean redraw on release
        self._drag = {}
        actions = getattr(self, "_focus_actions", None)
        if clicked and not self.mutex_mode and actions is not None:
            actions.show(fid)

    def _foc_en(self, fid):
        f = self.focuses[fid]
        base = tr(
            "hint.focus_summary",
            "{name}  •  Cost:{cost}  •  Effects:{effects}  •  Prereqs:{prereqs}",
            name=f.name,
            cost=f.cost,
            effects=len(f.effects),
            prereqs=sum(len(g) for g in f.prereqs),
        )
        offs = getattr(f, "offsets", [])
        if offs:
            off_strs = [
                f"x={o['x']} y={o['y']} [{o.get('trigger', '').strip()[:30]}]"
                for o in offs
            ]
            base += tr(
                "hint.focus_summary_offsets",
                "  •  Offsets: {offsets}",
                offsets="; ".join(off_strs),
            )
        self._hint(base)

    def _draw_canvas_legend(self):
        """Draw a compact pooled legend in the bottom-left for extra trees.

        Rows stack upward from the bottom edge, so only the ones that fit in
        the canvas height are drawn. Reuse their text items across frames and
        skip the Tk updates when the visible rows and canvas view are unchanged.
        """
        cv = self.cv
        pool = self._legend_pool
        used_before = self._legend_used
        if pool and not self._canvas_item_exists(pool[0]):
            pool = []
            used_before = 0
            self._legend_key = None
            self._legend_stack_key = None
        self._legend_pool = pool
        self._legend_used = used_before

        ch = cv.winfo_height()
        x, y = 8, ch - 8
        row_height = 14
        extra = self.workspace.extra_trees
        rows: list[tuple[str, str]] = []
        if extra:
            # Rows that fit between the bottom margin and the top of the canvas,
            # two of which are the header and the cross-tree note.
            max_rows = max(3, (ch - 8) // row_height)
            first = max(0, len(extra) - (max_rows - 2))
            if first:
                header = (f"■ … {first} more trees", theme.TEXT_DIM)
            else:
                header = ("■ Main tree", theme.FC_BORDER)
            rows.append(header)
            for idx in range(first, len(extra)):
                et = extra[idx]
                badge, col = self._get_tree_badge(idx + 1)
                label = f"{et.tree_type.capitalize()}: {et.metadata.tree_id}"
                rows.append((f"■ [{badge}] {label}", col))
            rows.append(("· · ·  cross-tree prereq", theme.TEXT_MUTED))

        key = (ch, tuple(rows))
        stack_key = (
            ch,
            self.zoom,
            tuple(self.offset),
            getattr(self.focuses, "revision", None),
        )
        if key == self._legend_key:
            if rows and stack_key != self._legend_stack_key:
                cv.tag_raise("legend")
                self._legend_stack_key = stack_key
            return

        used = len(rows)
        for index, (label, color) in enumerate(reversed(rows)):
            ypos = y - index * row_height
            if index < len(pool):
                item = pool[index]
                cv.coords(item, x, ypos)
                cv.itemconfig(
                    item,
                    text=label,
                    fill=color,
                    anchor="sw",
                    font=(theme.UI_FONT, 8),
                    state="normal",
                )
            else:
                item = cv.create_text(
                    x,
                    ypos,
                    text=label,
                    fill=color,
                    anchor="sw",
                    font=(theme.UI_FONT, 8),
                    tags="legend",
                )
                pool.append(item)
        for item in pool[used:used_before]:
            cv.itemconfig(item, state="hidden")

        self._legend_used = used
        self._legend_key = key
        if rows:
            # New items were created after focus cards, and reused items can
            # have fallen behind cards created since the previous legend pass.
            cv.tag_raise("legend")
            self._legend_stack_key = stack_key
        else:
            self._legend_stack_key = None

    def _draw_cfp_markers(self):
        """Draw continuous_focus_position marker boxes on the canvas.

        HOI4 CFP values are in internal pixel units (XGRID/YGRID multiples).
        We convert: grid_coord = cfp_value / GRID_SIZE.
        """
        self.cv.delete("cfp_marker")
        z = self.zoom
        if z < _CFP_MARKER_MIN_ZOOM:
            return
        cv = self.cv
        vis_rect = self._visible_rect()
        # 2× the old size: half-extent is now BOX*z instead of BOX*z/2
        h = BOX * z
        font_sz = max(8, int(9 * z))
        lw = max(2, int(2.5 * z))

        def _draw_box(gx, gy, color, label):
            if vis_rect is not None and not focus_visible(gx, gy, vis_rect):
                return
            cx, cy = self.w2c(gx, gy)
            # Recreated markers sit above retained legend items even when the
            # viewport and focus revision are unchanged.
            self._legend_stack_key = None
            # Subtle tinted fill via stipple (tkinter has no native alpha)
            cv.create_rectangle(
                cx - h,
                cy - h,
                cx + h,
                cy + h,
                outline=color,
                fill=color,
                stipple="gray12",
                width=lw,
                dash=(max(4, int(6 * z)), max(3, int(4 * z))),
                tags="cfp_marker",
            )
            cv.create_text(
                cx,
                cy,
                text=label,
                fill=color,
                anchor="center",
                font=(theme.UI_FONT, font_sz, "bold"),
                width=max(60, int(h * 1.8)),
                tags="cfp_marker",
            )

        main = self.workspace.main_tree.metadata
        if main.cfp_x is not None and main.cfp_y is not None:
            _draw_box(
                main.cfp_x / XGRID,
                main.cfp_y / YGRID,
                theme.CYAN,
                tr("canvas.cfp_label", "Continuous\nFocus Position"),
            )

        for idx, et in enumerate(self.workspace.extra_trees, start=1):
            cfp_x, cfp_y = et.metadata.cfp_x, et.metadata.cfp_y
            if cfp_x is not None and cfp_y is not None:
                badge, _ = self._get_tree_badge(idx)
                if et.tree_type == "joint":
                    col = theme.PURPLE_DEEP
                else:
                    col = theme.AMBER
                _draw_box(
                    cfp_x / XGRID,
                    cfp_y / YGRID,
                    col,
                    tr(
                        "canvas.cfp_label_extra_tree",
                        "Continuous\nFocus Position\n[{badge}]",
                        badge=badge,
                    ),
                )

    def _toggle_grid(self):
        """Toggle canvas grid visibility."""
        self._grid_on = not self._grid_on
        # Force _draw_grid to rebuild (it honours _grid_on).
        self._grid_key = None
        self._redraw()

    def _toggle_minimap(self):
        """Show or hide the minimap overlay in the bottom-right corner."""
        self._mm_visible = not self._mm_visible
        mm = self._mm_canvas
        if self._mm_visible:
            if mm is None or not mm.winfo_exists():
                mm = self._mm_canvas = self._create_minimap()
            mm.place(
                relx=1.0,
                rely=1.0,
                anchor="se",
                x=-8,
                y=-8,
                width=self._MM_WIDTH,
                height=self._MM_HEIGHT,
            )
            tk.Misc.tkraise(mm)
            self._draw_minimap()
        elif mm is not None:
            try:
                mm.place_forget()
            except tk.TclError:
                pass

    def _create_minimap(self) -> tk.Canvas:
        mm = tk.Canvas(
            self.cv,
            bg=theme.BG_DEEP,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
            cursor="crosshair",
        )
        mm.bind("<ButtonPress-1>", self._mm_click)
        mm.bind("<B1-Motion>", self._mm_click)
        close = tk.Label(
            mm,
            text="×",
            bg=theme.BG_DEEP,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9, "bold"),
            cursor="hand2",
        )
        close.place(relx=1.0, rely=0, anchor="ne", x=-2, y=2)
        close.bind("<ButtonPress-1>", lambda _event: self._toggle_minimap())
        return mm

    def _draw_minimap_content(self, mm, g2mm, scale):
        downsample = len(self.focuses) > self._MM_DOWNSAMPLE_THRESHOLD
        line_idx = 0
        if not downsample:
            for f in self.focuses.values():
                fx, fy = g2mm(f.x, f.y)
                for group in f.prereqs:
                    for parent_id in group:
                        parent = self.focuses.get(parent_id)
                        if parent is None:
                            continue
                        px, py = g2mm(parent.x, parent.y)
                        if line_idx < len(self._mm_line_pool):
                            item = self._mm_line_pool[line_idx]
                            mm.coords(item, fx, fy, px, py)
                            mm.itemconfig(item, state="normal")
                        else:
                            item = mm.create_line(
                                fx,
                                fy,
                                px,
                                py,
                                fill=theme.BORDER,
                                width=1,
                                tags="mm_content",
                            )
                            mm.tag_lower(item)
                            self._mm_line_pool.append(item)
                        line_idx += 1
        # Same high-water-mark rule as _draw_lines: only the slots this pass
        # freed need hiding, not every slot an earlier, bigger pass allocated.
        for index in range(line_idx, min(self._mm_line_used, len(self._mm_line_pool))):
            mm.itemconfig(self._mm_line_pool[index], state="hidden")
        self._mm_line_used = line_idx

        dot = max(2, int(scale * 0.45))
        dot_positions: Iterable[tuple[float, float, int]]
        if downsample:
            buckets: dict[tuple[int, int], tuple[float, float, int]] = {}
            for f in self.focuses.values():
                mx, my = g2mm(f.x, f.y)
                key = (int(mx), int(my))
                if key not in buckets:
                    buckets[key] = (mx, my, getattr(f, "tree_idx", 0))
            dot_positions = buckets.values()
        else:
            dot_positions = (
                (*g2mm(f.x, f.y), getattr(f, "tree_idx", 0))
                for f in self.focuses.values()
            )
        dot_idx = 0
        for mx, my, tree_idx in dot_positions:
            _, color = self._get_tree_badge(tree_idx)
            if tree_idx == 0:
                color = theme.BORDER_G
            if dot_idx < len(self._mm_dot_pool):
                item = self._mm_dot_pool[dot_idx]
                mm.coords(item, mx - dot, my - dot, mx + dot, my + dot)
                mm.itemconfig(item, fill=color, state="normal")
            else:
                item = mm.create_rectangle(
                    mx - dot,
                    my - dot,
                    mx + dot,
                    my + dot,
                    fill=color,
                    outline="",
                    tags="mm_content",
                )
                self._mm_dot_pool.append(item)
            dot_idx += 1
        for index in range(dot_idx, min(self._mm_dot_used, len(self._mm_dot_pool))):
            mm.itemconfig(self._mm_dot_pool[index], state="hidden")
        self._mm_dot_used = dot_idx

    def _draw_minimap(self):
        """Render all focuses as small colored dots plus the viewport rectangle.

        Dots and prereq lines come from a pooled item list (like
        ``_draw_lines``'s ``self._lines``): reused and re-coordinated across
        calls instead of deleted and recreated, since a >2k-focus load makes
        "delete everything, redraw everything" the expensive part of this
        method. CFP markers / viewport rect / label are a handful of items
        regardless of tree size, so they stay delete+recreate for simplicity,
        under their own ``mm_overlay`` tag so clearing them never touches the
        pooled dots/lines.

        Above ``_MM_DOWNSAMPLE_THRESHOLD`` focuses, dots are bucketed to one
        per occupied minimap-pixel cell and prereq lines are skipped — at
        that density individual lines/dots aren't legible anyway, and
        drawing one edge/focus is no longer cheap enough to do 20k+ times
        per minimap refresh.
        """
        if not self._mm_visible:
            return
        mm = self._mm_canvas
        if mm is None:
            return
        try:
            if not mm.winfo_exists():
                return
        except tk.TclError:
            return

        if not self.focuses:
            for index in range(min(self._mm_line_used, len(self._mm_line_pool))):
                mm.itemconfig(self._mm_line_pool[index], state="hidden")
            for index in range(min(self._mm_dot_used, len(self._mm_dot_pool))):
                mm.itemconfig(self._mm_dot_pool[index], state="hidden")
            self._mm_line_used = 0
            self._mm_dot_used = 0
            mm.delete("mm_overlay")
            return

        self._scene_index.ensure(self.focuses, validate=False)
        MM_W = mm.winfo_width()
        MM_H = mm.winfo_height()
        # Tk reports 1 before the newly placed widget has real geometry.
        if MM_W <= 1:
            MM_W = self._MM_WIDTH
        if MM_H <= 1:
            MM_H = self._MM_HEIGHT
        margin = 10

        main = self.workspace.main_tree.metadata
        cfp_key = (
            main.cfp_x,
            main.cfp_y,
            tuple(
                (et.metadata.cfp_x, et.metadata.cfp_y)
                for et in self.workspace.extra_trees
            ),
        )
        bounds_key = (self._scene_index.revision, cfp_key)
        if self._mm_bounds_key != bounds_key:
            all_xs: list[float] = [f.x for f in self.focuses.values()]
            all_ys: list[float] = [f.y for f in self.focuses.values()]
            if main.cfp_x is not None:
                all_xs.append(main.cfp_x / XGRID)
            if main.cfp_y is not None:
                all_ys.append(main.cfp_y / YGRID)
            for et in self.workspace.extra_trees:
                if et.metadata.cfp_x is not None:
                    all_xs.append(et.metadata.cfp_x / XGRID)
                if et.metadata.cfp_y is not None:
                    all_ys.append(et.metadata.cfp_y / YGRID)
            self._mm_world_bounds = (
                min(all_xs) - 1,
                min(all_ys) - 1,
                max(all_xs) + 1,
                max(all_ys) + 1,
            )
            self._mm_bounds_key = bounds_key
        min_x, min_y, max_x, max_y = self._mm_world_bounds
        w_span = max(1.0, max_x - min_x)
        h_span = max(1.0, max_y - min_y)

        avail_w = MM_W - margin * 2
        avail_h = MM_H - margin * 2
        scale_x = avail_w / w_span
        scale_y = avail_h / h_span
        scale = min(scale_x, scale_y)

        # Center the content within the minimap
        ox = margin + (avail_w - w_span * scale) / 2
        oy = margin + (avail_h - h_span * scale) / 2

        # For click-to-pan
        self._mm_scale = scale
        self._mm_origin = (ox, oy)

        def g2mm(gx, gy):
            return ox + (gx - min_x) * scale, oy + (gy - min_y) * scale

        content_key = (bounds_key, MM_W, MM_H)
        if self._mm_content_key != content_key:
            self._draw_minimap_content(mm, g2mm, scale)
            self._mm_content_key = content_key

        # CFP markers, viewport rectangle, label: a handful of items
        # regardless of tree size, so plain delete+recreate is fine.
        mm.delete("mm_overlay")

        def _mm_cfp(gx, gy, col):
            mx, my = g2mm(gx, gy)
            s = max(3, int(scale * 0.6))
            mm.create_rectangle(
                mx - s,
                my - s,
                mx + s,
                my + s,
                outline=col,
                fill="",
                width=1,
                dash=(2, 2),
                tags="mm_overlay",
            )

        if main.cfp_x is not None and main.cfp_y is not None:
            _mm_cfp(main.cfp_x / XGRID, main.cfp_y / YGRID, theme.CYAN)
        for idx, et in enumerate(self.workspace.extra_trees, start=1):
            cfp_x, cfp_y = et.metadata.cfp_x, et.metadata.cfp_y
            if cfp_x is not None and cfp_y is not None:
                _, col = self._get_tree_badge(idx)
                _mm_cfp(cfp_x / XGRID, cfp_y / YGRID, col)

        try:
            cv_w = max(1, self.cv.winfo_width())
            cv_h = max(1, self.cv.winfo_height())
            vp_gx0 = -self.offset[0] / (XGRID * self.zoom)
            vp_gy0 = -self.offset[1] / (YGRID * self.zoom)
            vp_gx1 = vp_gx0 + cv_w / (XGRID * self.zoom)
            vp_gy1 = vp_gy0 + cv_h / (YGRID * self.zoom)
            vx0, vy0 = g2mm(vp_gx0, vp_gy0)
            vx1, vy1 = g2mm(vp_gx1, vp_gy1)
            mm.create_rectangle(
                vx0,
                vy0,
                vx1,
                vy1,
                outline=theme.BLUE_LIGHT,
                fill=theme.BLUE_LIGHT,
                stipple="gray12",
                width=1,
                tags="mm_overlay",
            )
        except tk.TclError:
            pass

        mm.create_text(
            4,
            MM_H - 4,
            text=tr("canvas.minimap_label", "M — minimap"),
            fill=theme.BORDER,
            anchor="sw",
            font=(theme.UI_FONT, 7),
            tags="mm_overlay",
        )

    def _mm_click(self, e):
        """Pan the main canvas to the position clicked on the minimap."""
        if not self._mm_scale:
            return
        min_x, min_y, _max_x, _max_y = self._mm_world_bounds
        ox, oy = self._mm_origin
        gx = min_x + (e.x - ox) / self._mm_scale
        gy = min_y + (e.y - oy) / self._mm_scale
        cw = self.cv.winfo_width()
        ch = self.cv.winfo_height()
        self.offset[0] = cw / 2 - gx * XGRID * self.zoom
        self.offset[1] = ch / 2 - gy * YGRID * self.zoom
        self._grid_key = None
        self._redraw_now(RedrawChannel.VIEW, reason="minimap-pan")

    def _fit_all(self, *, tree_idx=None):
        """Fit focuses into view by resetting pan/zoom.

        ``tree_idx``, if given, restricts the fitted bbox to one tree (e.g.
        0 for the main tree) instead of every loaded focus. Loading dozens
        of extra trees at once and still fitting all of them would zoom out
        far enough that nothing is left outside the viewport for culling to
        cull.
        """
        if not self.focuses:
            return
        focuses = list(self.focuses.values())
        if tree_idx is not None:
            scoped = [f for f in focuses if f.tree_idx == tree_idx]
            if scoped:
                focuses = scoped
        xs = [f.x for f in focuses]
        ys = [f.y for f in focuses]
        if not xs:
            return
        cw = self.cv.winfo_width() or 800
        ch = self.cv.winfo_height() or 600
        span_x = (max(xs) - min(xs) + 2) * XGRID
        span_y = (max(ys) - min(ys) + 2) * YGRID
        new_zoom = min(cw / max(span_x, 1), ch / max(span_y, 1), 2.0)
        new_zoom = max(new_zoom, MIN_ZOOM)
        self.zoom = new_zoom
        cx = (min(xs) + max(xs)) / 2
        cy = (min(ys) + max(ys)) / 2
        self.offset[0] = cw / 2 - cx * XGRID * self.zoom
        self.offset[1] = ch / 2 - cy * YGRID * self.zoom
        self._redraw_now(RedrawChannel.VIEW, reason="fit-all")
