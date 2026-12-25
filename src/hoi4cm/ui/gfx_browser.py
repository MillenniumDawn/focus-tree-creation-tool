"""Universal GFX browser and drag-to-place GFX editor.

Four dialogs, three shared across wizards and one owned by the main app:

* :func:`open_universal_gfx_browser` — pick any sprite from any mod GFX
  folder (decisions, ideas, goals, events, flags, interface, custom). Used
  by the decision / event / dyn-mod / spirit wizards.
* :func:`open_folder_gfx_browser` picks one sprite key from a caller-supplied
  folder list. Used by the spirit / event / dyn-mod wizards' picture fields.
* :func:`open_gfx_placement_editor` — drag-drop a few sprites on a mock
  decision panel and emit the matching ``interface/*.gfx`` code.
* :func:`open_focus_icon_browser` — the sidebar's Focus icon picker.
  Deliberately narrower than the universal browser: it only ever looks in
  ``gfx/interface/goals/``, and an icon without a sprite gets a
  ``GFX_focus_``-prefixed key, which export can declare. Kept separate rather
  than folded into the universal browser (see the class docstring there for
  why); see ``docs/dev/monolith-migration.md`` for the fuller rationale.

Pillow is optional. If it's missing the tiles render with placeholder text
and the rest of the dialog still works.
"""

import os
import tkinter as tk
from collections.abc import Callable, Sequence
from pathlib import Path
from tkinter import filedialog, messagebox

from hoi4cm.core.i18n import tr
from hoi4cm.core.image import PIL_OK as _PIL_OK
from hoi4cm.core.image import PILImage as _PILImage
from hoi4cm.core.image import PILImageTk as _PILImageTk
from hoi4cm.mod.discovery import flat_image_paths, walk_image_paths
from hoi4cm.ui import theme
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.dialogs import setup_dialog
from hoi4cm.ui.error_report import report_error
from hoi4cm.ui.thumbnail_grid import ThumbnailItem, VirtualThumbnailGrid
from hoi4cm.ui.widgets import Debouncer


def _catalog_image_paths(catalog, *, under=None):
    return tuple(catalog.path_for(asset) for asset in catalog.query(under=under))


def _catalog_folder_groups(candidates, directory_paths):
    groups = []
    seen = set()
    normalized_dirs = tuple(
        (path, os.path.normcase(os.path.abspath(path))) for path in directory_paths
    )
    for label, folder, prefix in candidates:
        normalized_folder = os.path.normcase(os.path.abspath(folder))
        matching = [
            path
            for path, normalized in normalized_dirs
            if _path_is_under(normalized, normalized_folder)
        ]
        if not matching or normalized_folder in seen:
            continue
        seen.add(normalized_folder)
        groups.append((label, folder, prefix, True))
        children = set()
        for path in matching:
            rel = Path(os.path.relpath(path, folder))
            if not rel.parts or rel.parts == (".",) or rel.parts[0] == "..":
                continue
            children.add(rel.parts[0])
        for child in sorted(children):
            child_path = os.path.join(folder, child)
            normalized_child = os.path.normcase(os.path.abspath(child_path))
            if normalized_child in seen:
                continue
            seen.add(normalized_child)
            groups.append((f"  {label}/{child}", child_path, prefix, True))
    return groups


def _uncatalogued_custom_groups(groups, custom_dirs):
    result = list(groups)
    known_paths = {
        os.path.normcase(os.path.abspath(folder)) for _, folder, _, _ in result
    }
    for folder in custom_dirs:
        normalized_folder = os.path.normcase(os.path.abspath(folder))
        if normalized_folder in known_paths or not os.path.isdir(folder):
            continue
        known_paths.add(normalized_folder)
        label = os.path.basename(os.path.normpath(folder)) + " (custom)"
        result.append((label, folder, "GFX_", False))
    return result


def _path_is_under(path, parent):
    try:
        return os.path.commonpath((path, parent)) == parent
    except ValueError:
        return False


def _pairs_from_paths(paths, prefix, *, search="", catalog=None):
    """``(sprite name, path)`` of each image, filtered by either of them.

    ``catalog`` knows the sprites the mod declares. Without it, and for an image
    without a sprite, the name is ``prefix`` plus the file name.
    """
    search_text = search.strip().casefold()
    pairs = {}
    for path in sorted(paths, key=str.casefold):
        if catalog is None:
            name = prefix + Path(path).stem
        else:
            name = catalog.sprite_name(path, prefix)
        if name in pairs or (
            search_text
            and search_text not in path.casefold()
            and search_text not in name.casefold()
        ):
            continue
        pairs[name] = path
    return list(pairs.items())


def _filesystem_image_pairs(folder, prefix, *, search=""):
    search_text = search.strip().lower()
    paths = [
        path
        for path in walk_image_paths(folder)
        if not search_text
        or search_text in os.path.basename(path).lower()
        or search_text in os.path.dirname(path).lower()
    ]
    return _pairs_from_paths(paths, prefix, search=search_text)


# ─────────────────────────────────────────────────────────────────
# Universal browser
# ─────────────────────────────────────────────────────────────────
def open_universal_gfx_browser(
    win,
    on_select,
    title="GFX Browser",
    gfx_hints=None,
    *,
    index=None,
    config=None,
):
    """Open the universal GFX picker dialog.

    ``on_select(gfx_key, abs_path)`` is called on Confirm.
    ``gfx_hints`` is an optional list of folder category hints to pre-select
    (e.g. ``["decisions", "ideas"]``).
    ``index`` and ``config`` are passed in so this dialog does not read a
    process-wide mod object.
    """
    # ── Collect scannable folder groups ──────────────────────────────────
    folder_groups = []  # (group_label, abs_folder_path, gfx_prefix, catalogued)

    catalog = getattr(index, "graphics_catalog", None)
    if index is not None and index.loaded and index.root and catalog is not None:
        r = index.root
        candidates = [
            (
                "decisions icons",
                os.path.join("gfx", "interface", "decisions"),
                "GFX_decision_",
            ),
            ("decisions (root)", os.path.join("interface"), "GFX_decision_"),
            (
                "ideas",
                config.path_ideas_gfx if config is not None else "gfx/interface/ideas",
                "GFX_idea_",
            ),
            (
                "focus goals",
                config.path_goals if config is not None else "gfx/interface/goals",
                "GFX_focus_",
            ),
            (
                "event pictures",
                (
                    config.path_event_pictures
                    if config is not None
                    else os.path.join("gfx", "event_pictures")
                ),
                "GFX_event_",
            ),
            ("flags", os.path.join("gfx", "flags"), "GFX_flag_"),
            ("interface", os.path.join("gfx", "interface"), "GFX_"),
            ("interface (root)", os.path.join("interface"), "GFX_"),
        ]
        resolved_candidates = [
            (label, rel if os.path.isabs(rel) else os.path.join(r, rel), prefix)
            for label, rel, prefix in candidates
        ]
        custom_dirs = config.custom_gfx_dirs if config is not None else []
        for cdir in custom_dirs:
            resolved_candidates.append(
                (os.path.basename(os.path.normpath(cdir)) + " (custom)", cdir, "GFX_")
            )
        folder_groups = _catalog_folder_groups(
            resolved_candidates, catalog.directory_paths()
        )
        folder_groups = _uncatalogued_custom_groups(folder_groups, custom_dirs)

    if not folder_groups:
        folder = filedialog.askdirectory(
            title=tr("filedialog.select_gfx_folder", "Select GFX folder"),
            parent=win,
        )
        if not folder:
            return
        folder_groups = [("(selected)", folder, "GFX_", False)]

    bwin = tk.Toplevel(win)
    bwin.title(title)
    bwin.configure(bg=theme.BG_DARK)
    setup_dialog(bwin, win, 1000, 640)
    bwin.resizable(True, True)

    top_bar = tk.Frame(bwin, bg=theme.BG_DARK)
    top_bar.pack(fill="x", padx=8, pady=(6, 0))
    tk.Label(
        top_bar,
        text="🔍",
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 11),
    ).pack(side="left", padx=(0, 4))
    search_var = tk.StringVar()
    search_ent = tk.Entry(
        top_bar,
        textvariable=search_var,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    search_ent.pack(side="left", fill="x", expand=True, ipady=4)
    status_lbl = tk.Label(
        top_bar,
        text=tr("gfx.select_folder", "select a folder"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    )
    status_lbl.pack(side="right", padx=8)

    def _add_custom():
        d = filedialog.askdirectory(
            title=tr("filedialog.add_custom_gfx_folder", "Add custom GFX folder"),
            parent=bwin,
        )
        if d:
            normalized = os.path.normcase(os.path.abspath(d))
            known_paths = {
                os.path.normcase(os.path.abspath(group[1])) for group in folder_groups
            }
            if normalized not in known_paths:
                folder_groups.append(
                    (
                        os.path.basename(os.path.normpath(d)) + " (custom)",
                        d,
                        "GFX_",
                        False,
                    )
                )
                folder_lb.insert(
                    "end", "  " + os.path.basename(os.path.normpath(d)) + " (custom)"
                )
            custom_dirs = [] if config is None else config.custom_gfx_dirs
            configured_paths = {
                os.path.normcase(os.path.abspath(path)) for path in custom_dirs
            }
            if normalized not in configured_paths and config is not None:
                config.custom_gfx_dirs.append(d)

    tk.Button(
        top_bar,
        text=tr("gfx.add_folder", "+ Add Folder"),
        command=_add_custom,
        bg=theme.BG_CARD,
        fg=theme.TEAL,
        relief="flat",
        font=(theme.UI_FONT, 9),
        cursor="hand2",
        padx=8,
        pady=3,
    ).pack(side="right", padx=4)

    tk.Frame(bwin, bg=theme.BORDER_G, height=1).pack(fill="x", padx=4, pady=(4, 0))

    body_f = tk.Frame(bwin, bg=theme.BG_DARK)
    body_f.pack(fill="both", expand=True, padx=6, pady=6)
    lf = tk.Frame(body_f, bg=theme.BG_PANEL, width=210)
    lf.pack(side="left", fill="y", padx=(0, 5))
    lf.pack_propagate(False)
    tk.Label(
        lf,
        text=tr("gfx.folders", "  FOLDERS"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        anchor="w",
        pady=5,
    ).pack(fill="x")
    tk.Frame(lf, bg=theme.BORDER_G, height=1).pack(fill="x")
    folder_lb = tk.Listbox(
        lf,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        selectbackground=theme.BLUE,
        selectforeground=theme.TEXT,
        font=(theme.MONO_FONT, 9),
        relief="flat",
        bd=0,
        activestyle="none",
        highlightthickness=0,
    )
    fsb = ThemedScrollbar(lf, orient="vertical", command=folder_lb.yview)
    folder_lb.configure(yscrollcommand=fsb.set)
    fsb.pack(side="right", fill="y")
    folder_lb.pack(fill="both", expand=True, pady=4, padx=2)
    for lbl2, _, _, _ in folder_groups:
        folder_lb.insert("end", lbl2)

    rf = tk.Frame(body_f, bg=theme.BG_DARK)
    rf.pack(side="left", fill="both", expand=True)
    cv_f = tk.Frame(rf, bg=theme.BG_PANEL)
    cv_f.pack(fill="both", expand=True)

    bot_f = tk.Frame(bwin, bg=theme.BG_DARK)
    bot_f.pack(fill="x", padx=10, pady=6)
    sel_var = tk.StringVar(value="")
    tk.Label(
        bot_f,
        textvariable=sel_var,
        bg=theme.BG_DARK,
        fg=theme.BLUE,
        font=(theme.UI_FONT, 9),
    ).pack(side="left", padx=4)
    tk.Button(
        bot_f,
        text=tr("common.cancel", "Cancel"),
        command=bwin.destroy,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=4,
        cursor="hand2",
    ).pack(side="right", padx=4)
    sel_btn = tk.Button(
        bot_f,
        text=tr("common.select", "Select"),
        bg=theme.GREEN_BG_DIM,
        fg=theme.GREEN_DIM,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=14,
        pady=5,
        cursor="arrow",
        state="disabled",
    )
    sel_btn.pack(side="right")
    sel_path = [None]

    def _do_select():
        if sel_var.get() and sel_path[0]:
            on_select(sel_var.get(), sel_path[0])
            bwin.destroy()

    sel_btn.config(command=_do_select)

    def _on_sel_change(*_):
        v = sel_var.get()
        if v:
            sel_btn.config(
                bg=theme.GREEN_BG, fg=theme.ON_ACCENT, cursor="hand2", state="normal"
            )
        else:
            sel_btn.config(
                bg=theme.GREEN_BG_DIM,
                fg=theme.GREEN_DIM,
                cursor="arrow",
                state="disabled",
            )

    sel_var.trace_add("write", _on_sel_change)

    def _select_grid_item(item):
        sel_var.set(item.key)
        sel_path[0] = item.path

    def _grid_label(item):
        return item.key[:16] + "…" if len(item.key) > 16 else item.key

    grid = VirtualThumbnailGrid(
        cv_f,
        image_size=(80, 70),
        preserve_aspect=True,
        label_text=_grid_label,
        on_select=_select_grid_item,
        on_activate=lambda _item: _do_select(),
    )
    grid.pack(fill="both", expand=True)

    def _rebuild_grid(pairs):
        sel_var.set("")
        sel_path[0] = None
        grid.set_items([ThumbnailItem(key, path) for key, path in pairs])
        if not pairs:
            status_lbl.config(text=tr("gfx.images_count", "{count} images", count=0))
            return
        status_lbl.config(
            text=tr("gfx.images_count", "{count} images", count=len(pairs))
        )

    def _load_folder(idx):
        if idx < 0 or idx >= len(folder_groups):
            return
        lbl2, fpath, pfx, catalogued = folder_groups[idx]
        status_lbl.config(text=tr("gfx.scanning", "scanning..."))
        bwin.update_idletasks()
        if catalogued:
            pairs = _pairs_from_paths(
                _catalog_image_paths(catalog, under=fpath),
                pfx,
                search=search_var.get(),
                catalog=catalog,
            )
        else:
            pairs = _filesystem_image_pairs(fpath, pfx, search=search_var.get())
        _rebuild_grid(pairs)

    def _on_folder_select(evt=None):
        search_later.cancel()
        s = folder_lb.curselection()
        if s:
            _load_folder(s[0])

    search_later = Debouncer(bwin, 300, _on_folder_select)
    folder_lb.bind("<<ListboxSelect>>", _on_folder_select)
    search_var.trace_add("write", search_later)

    hint_kws = gfx_hints or []
    pre_sel = 0
    for hi, (lbl2, _, _, _) in enumerate(folder_groups):
        if any(h.lower() in lbl2.lower() for h in hint_kws):
            pre_sel = hi
            break
    folder_lb.selection_set(pre_sel)
    _load_folder(pre_sel)


# ─────────────────────────────────────────────────────────────────
# Drag-to-place editor
# ─────────────────────────────────────────────────────────────────
def open_gfx_placement_editor(
    win, initial_items=None, on_confirm=None, *, index=None, config=None
):
    """Drag icons/pictures on a mock decision panel and emit matching GFX code.

    ``initial_items`` is a list of dicts ``{gfx_key, abs_path, role, x, y, w, h}``.
    ``on_confirm(items, generated_code)`` fires on Confirm.
    """
    CANVAS_W = 460
    CANVAS_H = 320

    pwin = tk.Toplevel(win)
    pwin.title(tr("gfx_placement.title", "GFX Placement Editor"))
    pwin.configure(bg=theme.BG_DARK)
    setup_dialog(pwin, win, 900, 620, escape=False)
    pwin.resizable(True, True)

    tk.Label(
        pwin,
        text=tr("gfx_placement.header", "GFX PLACEMENT EDITOR"),
        bg=theme.BG_DARK,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 10, "bold"),
        pady=6,
    ).pack(fill="x", padx=12)
    tk.Label(
        pwin,
        text=tr(
            "gfx_placement.description",
            "Drag images to position them. "
            "The tool writes the GFX code matching your layout.",
        ),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "italic"),
    ).pack(fill="x", padx=12)
    tk.Frame(pwin, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(4, 0))

    body = tk.Frame(pwin, bg=theme.BG_DARK)
    body.pack(fill="both", expand=True)

    left_f = tk.Frame(body, bg=theme.BG_DARK)
    left_f.pack(side="left", fill="both", expand=True, padx=8, pady=8)
    tk.Label(
        left_f,
        text=tr(
            "gfx_placement.preview_header",
            "  Decision panel preview  (drag GFX items to position)",
        ),
        bg=theme.BG_DARK,
        fg=theme.TEAL,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
    ).pack(fill="x")
    cv_place = tk.Canvas(
        left_f,
        bg=theme.BG_CARD,
        width=CANVAS_W,
        height=CANVAS_H,
        highlightthickness=2,
        highlightbackground=theme.BORDER_G,
        relief="flat",
    )
    cv_place.pack(padx=4, pady=4)

    cv_place.create_rectangle(0, 0, CANVAS_W, 36, fill=theme.BG_PANEL, outline="")
    cv_place.create_text(
        30,
        18,
        text=tr("gfx_placement.category_name", "📁  Category Name"),
        fill=theme.TEXT_SOFT,
        font=("Palatino Linotype", 11, "bold"),
        anchor="w",
    )
    cv_place.create_line(0, 36, CANVAS_W, 36, fill=theme.BORDER_G)
    cv_place.create_text(
        12,
        55,
        text=tr(
            "gfx_placement.category_description",
            "Category description text goes here...",
        ),
        fill=theme.TEXT_DIM,
        font=("Palatino Linotype", 9),
        anchor="w",
    )
    cv_place.create_line(0, 120, CANVAS_W, 120, fill=theme.BORDER_G)
    for i, lbl in enumerate(["Decision Name 1", "Decision Name 2", "Decision Name 3"]):
        y = 130 + i * 32
        cv_place.create_rectangle(
            0,
            y,
            CANVAS_W,
            y + 30,
            fill=theme.BG_PANEL if i % 2 else theme.BG_PANEL,
            outline="",
        )
        cv_place.create_rectangle(
            8, y + 4, 30, y + 26, fill=theme.BORDER, outline=theme.BORDER_G
        )
        cv_place.create_text(
            38,
            y + 15,
            text=lbl,
            fill=theme.TEXT_SOFT,
            font=("Palatino Linotype", 10),
            anchor="w",
        )
        cv_place.create_oval(
            CANVAS_W - 20, y + 9, CANVAS_W - 8, y + 21, fill=theme.GREEN, outline=""
        )

    grid_on = tk.BooleanVar(value=True)
    _grid_ids = []

    def _draw_grid():
        for gid in _grid_ids:
            cv_place.delete(gid)
        _grid_ids.clear()
        if not grid_on.get():
            return
        for x in range(0, CANVAS_W, 20):
            _grid_ids.append(
                cv_place.create_line(x, 0, x, CANVAS_H, fill=theme.BG_CARD)
            )
        for y in range(0, CANVAS_H, 20):
            _grid_ids.append(
                cv_place.create_line(0, y, CANVAS_W, y, fill=theme.BG_CARD)
            )

    _draw_grid()
    grid_on.trace_add("write", lambda *_: _draw_grid())

    snap_on = tk.BooleanVar(value=True)
    GRID_SIZE = 20

    def _snap(v):
        return round(v / GRID_SIZE) * GRID_SIZE if snap_on.get() else v

    items = list(initial_items or [])
    _drag_state = {"active": None, "ox": 0, "oy": 0}
    # Entry variables per placed item (keyed by id; items are dicts).
    _dim_vars: dict[int, dict[str, tk.StringVar]] = {}
    _syncing = [False]

    def _sync_dims(item):
        """Show the item's current x/y/w/h in its entries without re-triggering."""
        _syncing[0] = True
        try:
            for attr, sv in _dim_vars.get(id(item), {}).items():
                sv.set(str(item[attr]))
        finally:
            _syncing[0] = False

    def _load_img(path, max_w, max_h):
        try:
            if (
                _PIL_OK
                and _PILImage is not None
                and _PILImageTk is not None
                and os.path.exists(path)
            ):
                alts = [path] + [
                    os.path.splitext(path)[0] + ext
                    for ext in (".png", ".tga", ".dds")
                    if os.path.exists(os.path.splitext(path)[0] + ext)
                    and os.path.splitext(path)[0] + ext != path
                ]
                for tp in alts:
                    try:
                        pil = _PILImage.open(tp).convert("RGBA")
                        rs = getattr(
                            _PILImage, "LANCZOS", getattr(_PILImage, "ANTIALIAS", 1)
                        )
                        pw, ph = pil.size
                        ratio = min(max_w / max(pw, 1), max_h / max(ph, 1), 1.0)
                        pil = pil.resize(
                            (max(1, int(pw * ratio)), max(1, int(ph * ratio))),
                            rs,
                        )
                        return _PILImageTk.PhotoImage(pil)
                    except OSError, ValueError, RuntimeError, AttributeError:
                        pass
        except OSError, ValueError, RuntimeError:
            pass
        return None

    def _render_item(item):
        if "canvas_id" in item:
            cv_place.delete(item["canvas_id"])
        if "label_id" in item:
            cv_place.delete(item["label_id"])
        if "border_id" in item:
            cv_place.delete(item["border_id"])
        x, y, w, h = item["x"], item["y"], item["w"], item["h"]
        bid = cv_place.create_rectangle(
            x,
            y,
            x + w,
            y + h,
            outline=theme.GOLD if item["role"] == "picture" else theme.BLUE,
            width=2,
            dash=(4, 2),
            fill="",
        )
        if item.get("img_ref"):
            cid = cv_place.create_image(
                x + w // 2,
                y + h // 2,
                image=item["img_ref"],
                anchor="center",
            )
        else:
            cid = cv_place.create_rectangle(
                x + 2,
                y + 2,
                x + w - 2,
                y + h - 2,
                fill=theme.BORDER,
                outline="",
            )
            cv_place.create_text(
                x + w // 2,
                y + h // 2,
                text="?",
                fill=theme.TEXT_DIM,
                font=(theme.UI_FONT, 16),
            )
        short = item["gfx_key"][-18:] if len(item["gfx_key"]) > 18 else item["gfx_key"]
        lid = cv_place.create_text(
            x + w // 2,
            y + h + 10,
            text=short,
            fill=theme.TEXT_DIM,
            font=(theme.UI_FONT, 7),
            width=w + 20,
        )
        item["canvas_id"] = cid
        item["label_id"] = lid
        item["border_id"] = bid
        for obj in (bid, cid):
            cv_place.tag_bind(
                obj, "<ButtonPress-1>", lambda e, it=item: _drag_start(e, it)
            )
            cv_place.tag_bind(obj, "<B1-Motion>", lambda e, it=item: _drag_move(e, it))
            cv_place.tag_bind(
                obj, "<ButtonRelease-1>", lambda e, it=item: _drag_end(e, it)
            )

    def _drag_start(e, item):
        _drag_state["active"] = item
        _drag_state["ox"] = e.x - item["x"]
        _drag_state["oy"] = e.y - item["y"]
        cv_place.tag_raise(item.get("canvas_id", ""))
        cv_place.tag_raise(item.get("border_id", ""))
        cv_place.tag_raise(item.get("label_id", ""))

    def _drag_move(e, item):
        if _drag_state["active"] is not item:
            return
        nx = e.x - _drag_state["ox"]
        ny = e.y - _drag_state["oy"]
        nx = max(0, min(nx, CANVAS_W - item["w"]))
        ny = max(0, min(ny, CANVAS_H - item["h"]))
        dx = nx - item["x"]
        dy = ny - item["y"]
        item["x"] = nx
        item["y"] = ny
        for obj_key in ("canvas_id", "border_id"):
            if item.get(obj_key):
                cv_place.move(item[obj_key], dx, dy)
        if item.get("label_id"):
            cv_place.move(item["label_id"], dx, dy)
        _sync_dims(item)
        _update_code()

    def _drag_end(e, item):
        item["x"] = _snap(item["x"])
        item["y"] = _snap(item["y"])
        _render_item(item)
        _sync_dims(item)
        _update_code()
        _drag_state["active"] = None

    def _add_item(gfx_key, abs_path, role="icon"):
        max_w, max_h = (60, 60) if role == "icon" else (120, 90)
        img = _load_img(abs_path, max_w, max_h)
        item = {
            "gfx_key": gfx_key,
            "abs_path": abs_path,
            "role": role,
            "x": 40,
            "y": 44,
            "w": max_w,
            "h": max_h,
            "img_ref": img,
        }
        used_positions = [(it["x"], it["y"]) for it in items]
        ox, oy = 40, 44
        while (ox, oy) in used_positions:
            ox += max_w + 10
        item["x"] = ox
        item["y"] = oy
        items.append(item)
        _render_item(item)
        _update_code()

    for it in items:
        if "img_ref" not in it:
            it["img_ref"] = _load_img(
                it.get("abs_path", ""), it.get("w", 60), it.get("h", 60)
            )
        _render_item(it)

    right_f = tk.Frame(body, bg=theme.BG_PANEL, width=360)
    right_f.pack(side="left", fill="y", padx=(0, 8), pady=8)
    right_f.pack_propagate(False)

    tk.Label(
        right_f,
        text=tr("gfx_placement.add_items", "  ADD GFX ITEMS"),
        bg=theme.BG_PANEL,
        fg=theme.GOLD,
        font=(theme.UI_FONT, 9, "bold"),
        anchor="w",
        pady=4,
    ).pack(fill="x")
    tk.Frame(right_f, bg=theme.BORDER_G, height=1).pack(fill="x")

    btn_row = tk.Frame(right_f, bg=theme.BG_PANEL)
    btn_row.pack(fill="x", padx=8, pady=6)

    def _browse_and_add(role):
        def _on_sel(gfx_key, path):
            _add_item(gfx_key, path, role)
            _update_props_list()

        open_universal_gfx_browser(
            pwin,
            _on_sel,
            title=tr("gfx_placement.pick_for_role", "Pick GFX for {role}", role=role),
            index=index,
            config=config,
            gfx_hints=(
                ["decisions", "ideas"]
                if role == "icon"
                else ["decisions", "ideas", "interface"]
            ),
        )

    tk.Button(
        btn_row,
        text=tr("gfx_placement.add_icon", "+ Add Icon"),
        command=lambda: _browse_and_add("icon"),
        bg=theme.BLUE_BG,
        fg=theme.BLUE,
        relief="flat",
        font=(theme.UI_FONT, 9),
        cursor="hand2",
        padx=10,
        pady=4,
    ).pack(side="left", padx=(0, 4))
    tk.Button(
        btn_row,
        text=tr("gfx_placement.add_picture", "+ Add Picture"),
        command=lambda: _browse_and_add("picture"),
        bg=theme.YELLOW_BG,
        fg=theme.GOLD,
        relief="flat",
        font=(theme.UI_FONT, 9),
        cursor="hand2",
        padx=10,
        pady=4,
    ).pack(side="left")

    opt_row = tk.Frame(right_f, bg=theme.BG_PANEL)
    opt_row.pack(fill="x", padx=8)
    tk.Checkbutton(
        opt_row,
        text=tr("common.grid", "Grid"),
        variable=grid_on,
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        activebackground=theme.BG_PANEL,
        selectcolor=theme.BG_CARD,
        font=(theme.UI_FONT, 9),
        cursor="hand2",
    ).pack(side="left")
    tk.Checkbutton(
        opt_row,
        text=tr("common.snap_to_grid", "Snap to grid"),
        variable=snap_on,
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        activebackground=theme.BG_PANEL,
        selectcolor=theme.BG_CARD,
        font=(theme.UI_FONT, 9),
        cursor="hand2",
    ).pack(side="left", padx=8)

    tk.Frame(right_f, bg=theme.BORDER_G, height=1).pack(fill="x", padx=4, pady=4)

    tk.Label(
        right_f,
        text=tr("gfx_placement.placed_items", "  PLACED ITEMS"),
        bg=theme.BG_PANEL,
        fg=theme.TEAL,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
    ).pack(fill="x")
    props_frame = tk.Frame(right_f, bg=theme.BG_PANEL)
    props_frame.pack(fill="x", padx=6)

    def _update_props_list():
        for w in props_frame.winfo_children():
            w.destroy()
        _dim_vars.clear()
        for i, it in enumerate(items):
            row2 = tk.Frame(
                props_frame,
                bg=theme.BG_CARD,
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
            )
            row2.pack(fill="x", pady=2)
            role_color = theme.BLUE if it["role"] == "icon" else theme.GOLD
            tk.Label(
                row2,
                text=it["role"].upper(),
                bg=theme.BG_CARD,
                fg=role_color,
                font=(theme.UI_FONT, 7),
                padx=4,
            ).pack(side="left")
            tk.Label(
                row2,
                text=it["gfx_key"][-22:],
                bg=theme.BG_CARD,
                fg=theme.TEXT,
                font=(theme.UI_FONT, 8),
                anchor="w",
            ).pack(side="left", fill="x", expand=True)
            for lbl2, attr in [("x", "x"), ("y", "y"), ("w", "w"), ("h", "h")]:
                sv = tk.StringVar(value=str(it[attr]))
                _dim_vars.setdefault(id(it), {})[attr] = sv

                # Tk passes (name, index, mode); keyword-only defaults keep
                # the item and field from being overwritten by them.
                def _on_dim(*_, it2=it, a=attr, sv2=sv):
                    if _syncing[0]:
                        return
                    try:
                        it2[a] = int(sv2.get())
                    except ValueError:
                        return  # half-typed value
                    _render_item(it2)
                    _update_code()

                sv.trace_add("write", _on_dim)
                tk.Label(
                    row2,
                    text=lbl2,
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 7),
                ).pack(side="left", padx=(4, 0))
                tk.Entry(
                    row2,
                    textvariable=sv,
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    font=(theme.MONO_FONT, 8),
                    width=4,
                    relief="flat",
                    insertbackground=theme.BLUE,
                ).pack(side="left")

            def _rm(i2=i):
                it2 = items[i2]
                for k in ("canvas_id", "label_id", "border_id"):
                    if it2.get(k):
                        cv_place.delete(it2[k])
                items.pop(i2)
                _update_props_list()
                _update_code()

            tk.Button(
                row2,
                text="✕",
                command=_rm,
                bg=theme.BG_CARD,
                fg=theme.RED,
                relief="flat",
                font=(theme.UI_FONT, 8),
                cursor="hand2",
                padx=4,
            ).pack(side="right")

    _update_props_list()

    tk.Frame(right_f, bg=theme.BORDER_G, height=1).pack(fill="x", padx=4, pady=4)

    tk.Label(
        right_f,
        text=tr("gfx_placement.generated_code", "  GENERATED GFX CODE"),
        bg=theme.BG_PANEL,
        fg=theme.GREEN,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
    ).pack(fill="x")
    code_text = tk.Text(
        right_f,
        bg=theme.BG_DEEP,
        fg=theme.GREEN,
        insertbackground=theme.BLUE,
        font=(theme.MONO_FONT, 8),
        relief="flat",
        height=10,
        wrap="none",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    code_text.pack(fill="both", expand=True, padx=6, pady=4)

    def _update_code(*_):
        code_text.config(state="normal")
        code_text.delete("1.0", "end")
        lines = ["# ── GFX positioning  (interface/*.gfx)"]
        lines.append("# Place this in any interface/*.gfx file in your mod\n")
        for it in items:
            role = it["role"]
            gk = it["gfx_key"]
            x, y, w, h = it["x"], it["y"], it["w"], it["h"]
            if role == "icon":
                lines.append("spriteType = {\n")
                lines.append(f'\tname = "{gk}"\n')
                lines.append(
                    f'\ttexturefile = "gfx/interface/decisions/'
                    f'{gk.replace("GFX_decision_", "")}.dds"\n'
                )
                lines.append("}\n")
                lines.append("# icon position in containerWindowType:\n")
                lines.append("# iconType = {\n")
                lines.append('#     name = "icon"\n')
                lines.append(f'#     spriteType = "{gk}"\n')
                lines.append(f"#     position = {{ x={x} y={y} }}\n")
                lines.append("# }\n")
            else:
                lines.append("spriteType = {\n")
                lines.append(f'\tname = "{gk}"\n')
                stem = gk.replace("GFX_decision_category_", "").replace(
                    "GFX_decision_", ""
                )
                lines.append(f'\ttexturefile = "gfx/interface/decisions/{stem}.dds"\n')
                lines.append("\tnoOfFrames = 1\n")
                lines.append("}\n")
                lines.append("# picture position in containerWindowType:\n")
                lines.append("# iconType = {\n")
                lines.append('#     name = "picture"\n')
                lines.append(f'#     spriteType = "{gk}"\n')
                lines.append(f"#     position = {{ x={x} y={y} }}\n")
                lines.append(f"#     size = {{ width={w} height={h} }}\n")
                lines.append("# }\n")
            lines.append("\n")
        lines.append("# ── Decision category localisation note:\n")
        lines.append("# picture requires a _desc localisation key to render in-game\n")
        code_text.insert("1.0", "".join(lines))
        code_text.config(state="disabled")

    _update_code()

    tk.Frame(pwin, bg=theme.BORDER_G, height=1).pack(fill="x")
    bot2 = tk.Frame(pwin, bg=theme.BG_DARK)
    bot2.pack(fill="x", padx=10, pady=6)
    tk.Button(
        bot2,
        text=tr("common.cancel", "Cancel"),
        command=pwin.destroy,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=4,
        cursor="hand2",
    ).pack(side="right", padx=4)

    def _confirm():
        code = code_text.get("1.0", "end-1c")
        if on_confirm:
            on_confirm(list(items), code)
        pwin.destroy()

    tk.Button(
        bot2,
        text=tr("gfx_placement.confirm", "Confirm Placement"),
        command=_confirm,
        bg=theme.GREEN_BG,
        fg=theme.GREEN,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=14,
        pady=5,
        cursor="hand2",
    ).pack(side="right")
    tk.Label(
        bot2,
        text=tr(
            "gfx_placement.positions_hint",
            "Positions are written to the GFX code panel",
        ),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "italic"),
    ).pack(side="left", padx=4)


def _browse_flat_folder(win, folder, on_select, current_gfx):
    """Fallback lazy browser for :func:`open_focus_icon_browser`.

    Used when no mod is loaded: one already-chosen folder, no recursion into
    subfolders, always ``GFX_focus_``-prefixed keys.
    """
    try:
        all_files = flat_image_paths(folder)
    except OSError as exc:
        report_error(str(exc), exc, parent=win)
        return
    if not all_files:
        messagebox.showinfo(
            tr("dialog.no_files.title", "No Files"),
            tr("dialog.no_gfx_files", "No .dds/.png/.tga files found."),
        )
        return
    pairs = [
        ("GFX_focus_" + os.path.splitext(os.path.basename(path))[0], path)
        for path in all_files
    ]
    fwin = tk.Toplevel(win)
    fwin.title(tr("gfx.browser.title", "GFX Browser"))
    fwin.configure(bg=theme.BG_DARK)
    setup_dialog(fwin, win, 700, 480, modal=False)
    cvf = tk.Frame(fwin, bg=theme.BG_PANEL)
    cvf.pack(fill="both", expand=True, padx=8, pady=8)
    selected_var = tk.StringVar(value=current_gfx)
    bot = tk.Frame(fwin, bg=theme.BG_DARK)
    bot.pack(fill="x", padx=8, pady=6)
    tk.Label(
        bot,
        textvariable=selected_var,
        bg=theme.BG_DARK,
        fg=theme.BLUE,
        font=(theme.UI_FONT, 9),
    ).pack(side="left")
    tk.Button(
        bot,
        text=tr("common.cancel", "Cancel"),
        command=fwin.destroy,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=4,
        cursor="hand2",
    ).pack(side="right", padx=4)

    def _apply():
        on_select(selected_var.get())
        fwin.destroy()

    tk.Button(
        bot,
        text=tr("common.select", "Select"),
        command=_apply,
        bg=theme.GREEN_BG,
        fg=theme.ON_ACCENT,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=14,
        pady=5,
        cursor="hand2",
    ).pack(side="right")

    def _flat_label(item):
        short = item.key.replace("GFX_focus_", "")
        return short[:16] + "..." if len(short) > 16 else short

    grid = VirtualThumbnailGrid(
        cvf,
        label_text=_flat_label,
        on_select=lambda item: selected_var.set(item.key),
        on_activate=lambda _item: _apply(),
    )
    grid.pack(fill="both", expand=True)
    grid.set_items(
        [ThumbnailItem(key, path) for key, path in pairs], selected_key=current_gfx
    )


# ─────────────────────────────────────────────────────────────────
# Focus icon browser (sidebar "Icon GFX name" field)
# ─────────────────────────────────────────────────────────────────
def open_focus_icon_browser(win, on_select, current_gfx="", *, index=None, config=None):
    """Open the focus-goal icon picker for the sidebar's Icon GFX field.

    Narrower than :func:`open_universal_gfx_browser`: this dialog only ever
    browses ``gfx/interface/goals/`` (plus its subfolders). It hands back the
    sprite the mod declares for the icon, or ``GFX_focus_`` plus the file name
    if there is none. ``on_select(gfx_key)`` is called on Confirm (no path — this
    callsite only ever wants the name). ``current_gfx`` is the field's
    existing value: picking the same value back still enables Select, just
    with a dimmer highlight than picking something new.

    Falls back to a flat, non-recursive folder browse (``askdirectory``) via
    :func:`_browse_flat_folder` if no mod is loaded, or if the mod has no
    ``gfx/interface/goals/`` folder.
    """
    if config is None:
        path_goals = os.path.join("gfx", "interface", "goals")
    else:
        path_goals = config.path_goals
    if index is None or not index.loaded or not index.root:
        folder = filedialog.askdirectory(
            title=tr("filedialog.select_icon_folder", "Select folder with icon files")
        )
        if folder:
            _browse_flat_folder(win, folder, on_select, current_gfx)
        return

    catalog = index.graphics_catalog
    if os.path.isabs(path_goals):
        goals_root = path_goals
    else:
        goals_root = os.path.join(index.root, path_goals)
    goals_root = os.path.normcase(os.path.abspath(goals_root))
    goal_paths = _catalog_image_paths(catalog, under=goals_root) if catalog else ()
    if not goal_paths:
        fallback_root = os.path.join(index.root, "gfx", "interface")
        fallback_paths = (
            _catalog_image_paths(catalog, under=fallback_root) if catalog else ()
        )
        if fallback_paths:
            goals_root = os.path.normcase(os.path.abspath(fallback_root))
            goal_paths = fallback_paths
    if not goal_paths:
        messagebox.showinfo(
            tr("dialog.not_found.title", "Not Found"),
            tr(
                "dialog.gfx_goals_not_found",
                "Could not find gfx/interface/goals/ in mod.",
            ),
        )
        return

    folders = []
    loose = [
        path
        for path in goal_paths
        if os.path.normcase(os.path.abspath(os.path.dirname(path))) == goals_root
    ]
    if loose:
        folders.append(("[goals root]", goals_root))
    children = {
        Path(os.path.relpath(path, goals_root)).parts[0]
        for path in goal_paths
        if len(Path(os.path.relpath(path, goals_root)).parts) > 1
    }
    folders.extend(
        (child, os.path.join(goals_root, child)) for child in sorted(children)
    )
    if not folders:
        messagebox.showinfo(
            tr("dialog.no_folders.title", "No Folders"),
            tr(
                "dialog.no_goal_subfolders",
                "No subfolders found in gfx/interface/goals/",
            ),
        )
        return

    gwin = tk.Toplevel(win)
    gwin.title(tr("gfx.browser.title", "GFX Browser"))
    gwin.configure(bg=theme.BG_DARK)
    setup_dialog(gwin, win, 900, 580, modal=False)
    gwin.resizable(True, True)

    panes = tk.Frame(gwin, bg=theme.BG_DARK)
    panes.pack(fill="both", expand=True, padx=8, pady=8)

    lf = tk.Frame(panes, bg=theme.BG_PANEL, width=200)
    lf.pack(side="left", fill="y", padx=(0, 6))
    lf.pack_propagate(False)
    tk.Label(
        lf,
        text=tr("gfx.folders", "  FOLDERS"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        anchor="w",
        pady=6,
    ).pack(fill="x")
    tk.Frame(lf, bg=theme.BORDER_G, height=1).pack(fill="x")
    folder_lb = tk.Listbox(
        lf,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        selectbackground=theme.BLUE,
        selectforeground=theme.TEXT,
        font=(theme.MONO_FONT, 9),
        relief="flat",
        bd=0,
        activestyle="none",
        highlightthickness=0,
    )
    fsb = ThemedScrollbar(lf, orient="vertical", command=folder_lb.yview)
    folder_lb.configure(yscrollcommand=fsb.set)
    fsb.pack(side="right", fill="y")
    folder_lb.pack(fill="both", expand=True, padx=2, pady=4)
    for display, _ in folders:
        folder_lb.insert("end", "  " + display)

    rf = tk.Frame(panes, bg=theme.BG_DARK)
    rf.pack(side="left", fill="both", expand=True)

    top_r = tk.Frame(rf, bg=theme.BG_DARK)
    top_r.pack(fill="x", pady=(0, 6))
    tk.Label(
        top_r,
        text=tr("gfx.filter", "Filter:"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left")
    search_var = tk.StringVar()
    tk.Entry(
        top_r,
        textvariable=search_var,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(side="left", padx=6, fill="x", expand=True, ipady=3)
    status_lbl = tk.Label(
        top_r,
        text=tr("gfx.select_folder", "select a folder"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    )
    status_lbl.pack(side="right", padx=6)

    cv_frame = tk.Frame(rf, bg=theme.BG_PANEL)
    cv_frame.pack(fill="both", expand=True)

    bot = tk.Frame(gwin, bg=theme.BG_DARK)
    bot.pack(fill="x", padx=10, pady=6)
    selected_var = tk.StringVar(value="")
    _initial_gfx = current_gfx
    tk.Label(
        bot,
        textvariable=selected_var,
        bg=theme.BG_DARK,
        fg=theme.BLUE,
        font=(theme.UI_FONT, 9),
    ).pack(side="left", padx=4)
    tk.Button(
        bot,
        text=tr("common.cancel", "Cancel"),
        command=gwin.destroy,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=4,
        cursor="hand2",
    ).pack(side="right", padx=4)

    def _apply():
        on_select(selected_var.get())
        gwin.destroy()

    _sel_btn = tk.Button(
        bot,
        text=tr("common.select", "Select"),
        command=_apply,
        bg=theme.GREEN_BG_DIM,
        fg=theme.GREEN_DIM,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=14,
        pady=5,
        cursor="arrow",
        state="disabled",
    )
    _sel_btn.pack(side="right")

    def _on_sel_change(*_):
        v = selected_var.get()
        if v and v != _initial_gfx:
            _sel_btn.config(
                bg=theme.GREEN_BG, fg=theme.ON_ACCENT, cursor="hand2", state="normal"
            )
        elif v:
            _sel_btn.config(
                bg=theme.GREEN_BG, fg=theme.GREEN_PALE, cursor="hand2", state="normal"
            )
        else:
            _sel_btn.config(
                bg=theme.GREEN_BG_DIM,
                fg=theme.GREEN_DIM,
                cursor="arrow",
                state="disabled",
            )

    selected_var.trace_add("write", _on_sel_change)

    def _focus_label(item):
        short = item.key.replace("GFX_focus_", "").replace("GFX_goal_", "")
        return short[:16] + "..." if len(short) > 16 else short

    grid = VirtualThumbnailGrid(
        cv_frame,
        label_text=_focus_label,
        on_select=lambda item: selected_var.set(item.key),
        on_activate=lambda _item: _apply(),
    )
    grid.pack(fill="both", expand=True)

    def _rebuild(pairs):
        selected_var.set("")
        grid.set_items([ThumbnailItem(key, path) for key, path in pairs])
        status_lbl.config(text=tr("gfx.icons_count", "{count} icons", count=len(pairs)))

    def _collect_files(folder_path):
        return _pairs_from_paths(
            _catalog_image_paths(catalog, under=folder_path),
            "GFX_focus_",
            search=search_var.get(),
            catalog=catalog,
        )

    def _load_folder(folder_path):
        status_lbl.config(text=tr("gfx.scanning", "scanning..."))
        gwin.update_idletasks()
        pairs = _collect_files(folder_path)
        _rebuild(pairs)

    def _on_folder_select(_event=None):
        search_later.cancel()
        sel = folder_lb.curselection()
        if not sel:
            return
        _load_folder(folders[sel[0]][1])

    search_later = Debouncer(gwin, 300, _on_folder_select)
    folder_lb.bind("<<ListboxSelect>>", _on_folder_select)
    search_var.trace_add("write", search_later)

    # Auto-select first folder
    if folders:
        folder_lb.selection_set(0)
        _load_folder(folders[0][1])


# ─────────────────────────────────────────────────────────────────
# Folder-list picker (wizard picture / icon fields)
# ─────────────────────────────────────────────────────────────────
def open_folder_gfx_browser(
    win: tk.Misc,
    *,
    title: str,
    folders: Sequence[tuple[str, str]],
    collect_pairs: Callable[[str, str], Sequence[tuple[str, str]]],
    on_select: Callable[[str], None],
    label_prefixes: Sequence[str],
    image_size: tuple[int, int] = (72, 72),
    preserve_aspect: bool = False,
) -> None:
    """Open a folder-list GFX picker that hands back one key.

    ``folders`` is ``(display, abs_path)`` rows for the left list.
    ``collect_pairs(folder_path, search_text)`` returns ``(gfx_key, path)``
    pairs for a folder and the filter box text. ``on_select(gfx_key)`` is
    called once on Select or double-click, then the dialog closes.
    ``label_prefixes`` are stripped from the tile labels.
    """
    bwin = tk.Toplevel(win)
    bwin.title(title)
    bwin.configure(bg=theme.BG_DARK)
    setup_dialog(bwin, win, 900, 580)
    bwin.resizable(True, True)

    panes = tk.Frame(bwin, bg=theme.BG_DARK)
    panes.pack(fill="both", expand=True, padx=8, pady=8)

    lf = tk.Frame(panes, bg=theme.BG_PANEL, width=200)
    lf.pack(side="left", fill="y", padx=(0, 6))
    lf.pack_propagate(False)
    tk.Label(
        lf,
        text=tr("gfx.folders", "  FOLDERS"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        anchor="w",
        pady=6,
    ).pack(fill="x")
    tk.Frame(lf, bg=theme.BORDER_G, height=1).pack(fill="x")
    folder_lb = tk.Listbox(
        lf,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        selectbackground=theme.BLUE,
        selectforeground=theme.TEXT,
        font=(theme.MONO_FONT, 9),
        relief="flat",
        bd=0,
        activestyle="none",
        highlightthickness=0,
    )
    fsb = ThemedScrollbar(lf, orient="vertical", command=folder_lb.yview)
    folder_lb.configure(yscrollcommand=fsb.set)
    fsb.pack(side="right", fill="y")
    folder_lb.pack(fill="both", expand=True, padx=2, pady=4)
    for display, _ in folders:
        folder_lb.insert("end", "  " + display)

    rf = tk.Frame(panes, bg=theme.BG_DARK)
    rf.pack(side="left", fill="both", expand=True)

    top_r = tk.Frame(rf, bg=theme.BG_DARK)
    top_r.pack(fill="x", pady=(0, 6))
    tk.Label(
        top_r,
        text=tr("common.filter", "Filter:"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left")
    search_var = tk.StringVar()
    tk.Entry(
        top_r,
        textvariable=search_var,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(side="left", padx=6, fill="x", expand=True, ipady=3)
    status_lbl = tk.Label(
        top_r,
        text=tr("gfx.select_folder_status", "select a folder"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    )
    status_lbl.pack(side="right", padx=6)

    bot = tk.Frame(bwin, bg=theme.BG_DARK)
    bot.pack(fill="x", padx=10, pady=6)
    selected_var = tk.StringVar(value="")
    tk.Label(
        bot,
        textvariable=selected_var,
        bg=theme.BG_DARK,
        fg=theme.BLUE,
        font=(theme.UI_FONT, 9),
    ).pack(side="left", padx=4)
    tk.Button(
        bot,
        text=tr("common.cancel", "Cancel"),
        command=bwin.destroy,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        relief="flat",
        font=(theme.UI_FONT, 9),
        padx=10,
        pady=4,
        cursor="hand2",
    ).pack(side="right", padx=4)

    def _apply():
        on_select(selected_var.get())
        bwin.destroy()

    sel_btn = tk.Button(
        bot,
        text=tr("common.select_arrow", "Select ->"),
        command=_apply,
        bg=theme.GREEN_BG_DIM,
        fg=theme.GREEN_DIM,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=14,
        pady=5,
        cursor="arrow",
        state="disabled",
    )
    sel_btn.pack(side="right")

    def _on_sel_change(*_):
        if selected_var.get():
            sel_btn.config(
                bg=theme.GREEN_BG, fg=theme.ON_ACCENT, cursor="hand2", state="normal"
            )
        else:
            sel_btn.config(
                bg=theme.GREEN_BG_DIM,
                fg=theme.GREEN_DIM,
                cursor="arrow",
                state="disabled",
            )

    selected_var.trace_add("write", _on_sel_change)

    def _label(item: ThumbnailItem) -> str:
        short = item.key
        for prefix in label_prefixes:
            short = short.replace(prefix, "")
        return short[:16] + "..." if len(short) > 16 else short

    grid = VirtualThumbnailGrid(
        rf,
        image_size=image_size,
        preserve_aspect=preserve_aspect,
        label_text=_label,
        on_select=lambda item: selected_var.set(item.key),
        on_activate=lambda _item: _apply(),
    )
    grid.pack(fill="both", expand=True)

    def _load_folder(folder_path: str) -> None:
        status_lbl.config(text=tr("gfx.scanning", "scanning..."))
        bwin.update_idletasks()
        pairs = collect_pairs(folder_path, search_var.get())
        grid.set_items(
            [ThumbnailItem(key, path) for key, path in pairs],
            selected_key=selected_var.get(),
        )
        status_lbl.config(text=tr("gfx.icons_count", "{count} icons", count=len(pairs)))

    def _on_folder_select(_event=None) -> None:
        search_later.cancel()
        selection = folder_lb.curselection()
        if selection:
            _load_folder(folders[selection[0]][1])

    search_later = Debouncer(bwin, 300, _on_folder_select)
    folder_lb.bind("<<ListboxSelect>>", _on_folder_select)
    search_var.trace_add("write", search_later)

    if folders:
        folder_lb.selection_set(0)
        _load_folder(folders[0][1])


__all__ = [
    "open_universal_gfx_browser",
    "open_gfx_placement_editor",
    "open_focus_icon_browser",
    "open_folder_gfx_browser",
]
