"""Tkinter UI helpers for HOI4 Content Maker."""

from hoi4cm.ui.editor_chrome import (
    EditorChrome,
    EditorStatus,
    configure_validation_style,
    editor_is_dirty,
    mark_editor_changed,
    mark_editor_saved,
    observe_selected_content,
    pending_editor_changes,
    update_editor_status,
    validation_completed,
    validation_signature,
)
from hoi4cm.ui.error_report import report_error
from hoi4cm.ui.file_errors import report_write_failure
from hoi4cm.ui.focus_actions import FocusActions
from hoi4cm.ui.focus_editor import FocusEditor, flush_pending_editor
from hoi4cm.ui.focus_spotlight import FocusSpotlight, SpotlightLayout, spotlight_layout
from hoi4cm.ui.gfx_browser import (
    open_focus_icon_browser,
    open_folder_gfx_browser,
    open_gfx_placement_editor,
    open_universal_gfx_browser,
)
from hoi4cm.ui.keyboard import nudge_selection
from hoi4cm.ui.lifecycle import ApplicationLifecycle
from hoi4cm.ui.menubar import build_menubar, build_status_notes
from hoi4cm.ui.project_sidebar import ProjectSidebar
from hoi4cm.ui.recovery import RecoveryController, invalidate_recovery
from hoi4cm.ui.settings_dialog import open_settings
from hoi4cm.ui.splash import show_splash
from hoi4cm.ui.sprite_images import SpriteImageCache
from hoi4cm.ui.startup_check import check_tk_startup
from hoi4cm.ui.tasks import (
    get_executor,
    make_progress,
    progress_modal,
    run_bg,
    shutdown_executor,
)
from hoi4cm.ui.theme import (
    BOX,
    ICONS,
    XGRID,
    YGRID,
)
from hoi4cm.ui.thumbnail_grid import ThumbnailItem, VirtualThumbnailGrid
from hoi4cm.ui.toolbar import build_canvas_toolbar, build_toolbar_row2
from hoi4cm.ui.tree_badges import build_tree_badges
from hoi4cm.ui.tutorial import TutorialController
from hoi4cm.ui.validation import ValidationController
from hoi4cm.ui.widgets import (
    Debouncer,
    ScrollableDropdown,
    Tooltip,
    UnderlinedTabButton,
    _safe_after,
    _safe_after_idle,
    grab_when_visible,
)

__all__ = [
    "configure_validation_style",
    "FocusSpotlight",
    "SpotlightLayout",
    "spotlight_layout",
    "editor_is_dirty",
    "observe_selected_content",
    "FocusActions",
    "FocusEditor",
    "flush_pending_editor",
    "EditorChrome",
    "EditorStatus",
    "mark_editor_saved",
    "mark_editor_changed",
    "pending_editor_changes",
    "update_editor_status",
    "validation_completed",
    "validation_signature",
    "check_tk_startup",
    "BOX",
    "ICONS",
    "Debouncer",
    "ScrollableDropdown",
    "SpriteImageCache",
    "ThumbnailItem",
    "Tooltip",
    "TutorialController",
    "UnderlinedTabButton",
    "VirtualThumbnailGrid",
    "ValidationController",
    "XGRID",
    "YGRID",
    "ApplicationLifecycle",
    "RecoveryController",
    "invalidate_recovery",
    "_safe_after",
    "_safe_after_idle",
    "build_menubar",
    "build_toolbar_row2",
    "build_canvas_toolbar",
    "build_status_notes",
    "ProjectSidebar",
    "build_tree_badges",
    "get_executor",
    "grab_when_visible",
    "make_progress",
    "nudge_selection",
    "open_focus_icon_browser",
    "open_folder_gfx_browser",
    "open_gfx_placement_editor",
    "open_settings",
    "open_universal_gfx_browser",
    "progress_modal",
    "report_error",
    "report_write_failure",
    "run_bg",
    "show_splash",
    "shutdown_executor",
]
