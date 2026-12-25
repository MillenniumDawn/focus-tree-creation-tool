"""Structural state contracts for the UI mixins hosted by ``App``.

These protocols describe the state shared at the mixin boundary.  Keeping the
common, persistent state here makes an absent or renamed host attribute a type
error instead of a silent default from ``getattr``.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Protocol

from hoi4cm.core.app_config import AppConfig
from hoi4cm.core.undo import UndoStack
from hoi4cm.focus_tree.validate import Severity
from hoi4cm.mod.index import ModIndex
from hoi4cm.models import EditorWorkspace, Focus, FocusDocument
from hoi4cm.ui.canvas_renderer import FocusCanvasBundle
from hoi4cm.ui.lifecycle import ApplicationLifecycle
from hoi4cm.ui.sprite_images import SpriteImageCache


class CanvasHost(Protocol):
    """What the canvas interaction and drawing mixin needs from its host.

    The mixin's own state is in ``CanvasMixin._init_canvas_state``.

    ``CanvasMixin`` binds this protocol as a type-check-time base only (the
    runtime mixin chain keeps ``Protocol`` out of ``App``'s MRO — see
    ``tests/test_app_mixin_mro.py``). Host-provided callbacks are declared
    as ``Callable`` data members so hosts that define methods or Mocks both
    satisfy them.
    """

    @property
    def focuses(self) -> FocusDocument: ...

    # Host sizing constants every subclass carries.
    CANVAS_MIN_SIZE: int
    CANVAS_EXPAND_STEP: int

    index: ModIndex
    cv: tk.Canvas
    workspace: EditorWorkspace
    offset: list[float]
    zoom: float
    selected: Focus | None
    _validation_worst: dict[int, Severity]
    _lifecycle: ApplicationLifecycle | None
    _fv_x: tk.StringVar
    _fv_y: tk.StringVar
    _coord_lbl: tk.Label
    # Host-provided callbacks (methods on the host, Mocks in test doubles).
    _push_undo: Callable[..., object]
    _select: Callable[..., bool | None]
    _deselect: Callable[..., None]
    _make_mutex: Callable[..., None]
    _end_mutex: Callable[..., None]
    _new_focus_at: Callable[..., None]
    _hint: Callable[..., None]
    _get_tree_badge: Callable[..., tuple[str, str]]
    _update_statusbar: Callable[..., None]
    _update_focus_list_selection: Callable[..., None]


class EffectsHost(Protocol):
    """State required by the sidebar effects mixin."""

    index: ModIndex
    app_config: AppConfig

    @property
    def focuses(self) -> FocusDocument: ...

    _undo_stack: UndoStack
    selected: Focus | None
    _eb_win: tk.Toplevel | None
    _effects_sig: object | None


class ModLoadingHost(Protocol):
    """State required by the mod-loading mixin."""

    index: ModIndex
    app_config: AppConfig
    images: SpriteImageCache
    edit_loc_file: str
    edit_ideas_file: str
    edit_events_file: str
    edit_decisions_file: str
    edit_decisions_cat_file: str
    edit_scripted_loc_file: str
    _mod_lbl: tk.Label
    cv: tk.Canvas
    _focus_bundles: dict[int, FocusCanvasBundle]
    _lifecycle: ApplicationLifecycle | None
    _config_write_warned: bool
    _mod_image_resource_registered: bool

    def _schedule_validation(self) -> None: ...
