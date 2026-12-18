# ruff: noqa: E501, F821, UP031, E741, B007, B008, B023, S311
# This file was extracted from hoi4_content_maker.py. The wizard body
# retains the original monolith's style (long lines, ambiguous names,
# percent-format strings, nested helpers referenced before def). Tightening
# any of this is a separate refactor.

"""Event builder wizard."""

import copy
import json
import os
import re
import textwrap
import tkinter as tk
from tkinter import filedialog, messagebox
from types import ModuleType
from typing import TYPE_CHECKING, cast

from hoi4cm.core import (
    autosave_path,
    get_logger,
    read_file_with_encoding,
    sanitize_component,
    tr,
)
from hoi4cm.core.image import PIL_OK, PILImage, PILImageTk
from hoi4cm.mod import WorkspaceFiles, glob_script_paths, read_localisation
from hoi4cm.script.syntax import match_brace, parse_block, tokenize
from hoi4cm.ui import (
    ThumbnailItem,
    VirtualThumbnailGrid,
    _safe_after,
    open_folder_gfx_browser,
    report_error,
    theme,
)
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.widgets import grab_when_visible
from hoi4cm.wizards import _generators
from hoi4cm.wizards._graphics import (
    browser_folders,
    collect_image_pairs,
    find_catalog_image,
)
from hoi4cm.wizards._image_loader import TkImageLoader
from hoi4cm.wizards._saves import save_events
from hoi4cm.wizards._shared import (
    format_save_summary,
    make_scrolled_listbox,
    open_effect_picker,
    open_trigger_picker,
    pack_action_footer,
)

if TYPE_CHECKING:

    class _PreviewCanvas(tk.Canvas):
        _img_ref: object


def _scalar_text(value, default: str) -> str:
    return value if isinstance(value, str) else default


_RAW_SCRIPT_TOKEN_RE = re.compile(
    r'#[^\n]*|"[^"]*"?|(?P<punct>[{}=])|(?P<bare>[^\s{}="#]+)'
)


def _top_level_raw_assignments(source):
    """Yield top-level assignments with their exact raw value spans."""
    position = 0
    depth = 0
    while match := _RAW_SCRIPT_TOKEN_RE.search(source, position):
        token = match.group()
        if token.startswith("#"):
            position = match.end()
            continue
        if depth == 0 and match.group("bare"):
            equals = _RAW_SCRIPT_TOKEN_RE.search(source, match.end())
            while equals and equals.group().startswith("#"):
                equals = _RAW_SCRIPT_TOKEN_RE.search(source, equals.end())
            value = (
                _RAW_SCRIPT_TOKEN_RE.search(source, equals.end())
                if equals and equals.group() == "="
                else None
            )
            while value and value.group().startswith("#"):
                value = _RAW_SCRIPT_TOKEN_RE.search(source, value.end())
            if value:
                if value.group() == "{":
                    close = match_brace(source, value.start())
                    end = min(close + 1, len(source))
                    yield token, source[value.start() : end], match.start(), end
                    position = end
                    continue
                yield token, value.group(), match.start(), value.end()
                position = value.end()
                continue
        if token == "{":
            depth += 1
        elif token == "}":
            depth = max(0, depth - 1)
        position = match.end()


def _raw_block_contents(value):
    return value[1:-1] if value.startswith("{") and value.endswith("}") else ""


def _event_text_value(value: object, default: str = "") -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return _scalar_text(value.get("text"), default)
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                return item["text"]
            if isinstance(item, str):
                return item
    return default


def _apply_event_text(event, fields, loc):
    """Keep each source key and resolve its text from ``loc``, else leave it blank.

    A key equal to ``<id>.t`` / ``<id>.d`` is stored as ``""`` so it keeps
    following the event ID; any other key is pinned on the record.
    """
    for field, suffix in (("title", "t"), ("desc", "d")):
        key = _event_text_value(fields.get(field))
        standard = f"{event.eid}.{suffix}"
        setattr(event, f"{field}_key", "" if key in ("", standard) else key)
        setattr(event, f"{field}_text", loc.get(key or standard, ""))


def _apply_event_metadata(event, etype, fields, loc):
    event.etype = etype
    event.eid = _scalar_text(fields.get("id"), event.eid)
    _apply_event_text(event, fields, loc)
    event.picture = _scalar_text(
        fields.get("picture"), "GFX_report_event_generic_handshake"
    )
    event.major = fields.get("major", "no") == "yes"
    event.fire_once = fields.get("fire_only_once", "no") == "yes"
    event.triggered = fields.get("is_triggered_only", "no") == "yes"
    event.hidden = fields.get("hidden", "no") == "yes"
    mtth = fields.get("mean_time_to_happen", {})
    if isinstance(mtth, dict):
        event.mtth_days = mtth.get("days", "")
        event.mtth_months = mtth.get("months", "")


def _apply_event_code(event, assignments):
    code_blocks = {"trigger_code": [], "immediate": []}
    for name, value, _, _ in assignments:
        if name not in ("trigger", "immediate") or not value.startswith("{"):
            continue
        code = textwrap.dedent(_raw_block_contents(value)).strip()
        field = "trigger_code" if name == "trigger" else "immediate"
        code_blocks[field].append(code)
    for field, blocks in code_blocks.items():
        if blocks:
            setattr(event, field, "\n".join(blocks))


def _import_event_option(option_value, loc):
    option_fields = parse_block(tokenize(option_value), 0)[0]
    option_name = option_fields.get("name", "opt")
    if not isinstance(option_name, str):
        option_name = "opt"
    option_body = _raw_block_contents(option_value)
    spans = [
        (start, end)
        for key, _, start, end in _top_level_raw_assignments(option_body)
        if key in ("name", "ai_chance")
    ]
    code_parts = []
    cursor = 0
    for start, end in sorted(spans):
        code_parts.append(option_body[cursor:start])
        cursor = end
    code_parts.append(option_body[cursor:])
    effects = textwrap.dedent("".join(code_parts)).strip()
    ai = option_fields.get("ai_chance", {})
    ai_value = (
        ai.get("base", ai.get("factor", "1")) if isinstance(ai, dict) else str(ai)
    )
    return {
        "name": option_name,
        "text": loc.get(option_name, ""),
        "effects": effects,
        "ai_chance": str(ai_value),
    }


def _event_options(assignments, eid, loc):
    options = [
        _import_event_option(value, loc)
        for name, value, _, _ in assignments
        if name == "option" and value.startswith("{")
    ]
    if options:
        return options
    return [
        {
            "name": f"{eid}.a",
            "text": "Option A",
            "effects": "",
            "ai_chance": "1",
        }
    ]


def build_event_import(source, make_record, *, loc=None):
    """Build event records from source text without constructing Tk widgets.

    ``loc`` maps localisation keys to text. Keys it lacks keep their key and
    get blank text.
    """
    loc = loc or {}
    imported = []
    for etype, event_value, _, _ in _top_level_raw_assignments(source):
        if etype not in ("country_event", "news_event") or not event_value.startswith(
            "{"
        ):
            continue
        fields = parse_block(tokenize(event_value), 0)[0]
        event = make_record()
        _apply_event_metadata(event, etype, fields, loc)
        assignments = list(_top_level_raw_assignments(_raw_block_contents(event_value)))
        _apply_event_code(event, assignments)
        event.options = _event_options(assignments, event.eid, loc)
        imported.append(event)
    return imported


def collect_event_state(events):
    """Snapshot the wizard's event list for headless generator calls.

    Returns a shallow copy so a generator reading the list cannot be
    affected by a concurrent mutation of the wizard's live list (the
    same reason the dialog's export path copies before rendering).
    Accepts any iterable; ``None`` becomes ``[]``.
    """
    if events is None:
        return []
    return list(events)


# Fields the event wizard persists in its autosave sidecar, in saved order.
EVENT_AUTOSAVE_FIELDS = (
    "eid",
    "etype",
    "title_text",
    "desc_text",
    "title_key",
    "desc_key",
    "picture",
    "major",
    "fire_once",
    "triggered",
    "hidden",
    "mtth_days",
    "mtth_months",
    "trigger_code",
    "immediate",
    "options",
)


def event_autosave_records(events):
    """Serialize known event fields while retaining nested values by copy."""
    return [
        {field: copy.deepcopy(getattr(ev, field)) for field in EVENT_AUTOSAVE_FIELDS}
        for ev in events
    ]


def restore_event_autosave(data, make_record):
    """Restore detached event records, or return ``None`` for empty/bad data.

    All saved fields, including keys from older builds unknown to this one,
    are retained. Records are built only after the complete payload validates.
    """
    if not isinstance(data, list) or not data:
        return None
    if not all(isinstance(record, dict) for record in data):
        return None
    records = []
    try:
        saved_records = copy.deepcopy(data)
        for saved in saved_records:
            event = make_record()
            for key, value in saved.items():
                setattr(event, key, value)
            records.append(event)
    except AttributeError, TypeError:
        return None
    return records


def open_event_wizard(app):
    """HOI4 Event Maker — uses main app theme (BG_DARK / BG_PANEL etc.)."""

    # ── Data model ───────────────────────────────────────────────────
    _n = [1]

    class _Ev:
        def __init__(self):
            self.uid = str(id(self))
            self.etype = "country_event"
            self.eid = f"my_namespace.{_n[0]}"
            _n[0] += 1
            self.title_text = "My Event Title"
            self.desc_text = "Describe what is happening in this event."
            # "" means the standard <eid>.t / <eid>.d; imports pin custom keys.
            self.title_key = ""
            self.desc_key = ""
            self.picture = "GFX_report_event_generic_handshake"
            self.major = False
            self.fire_once = False
            self.triggered = True
            self.hidden = False
            self.mtth_days = ""
            self.mtth_months = ""
            self.trigger_code = ""
            self.immediate = ""
            self.options = [
                {
                    "name": f"{self.eid}.a",
                    "text": "Option A",
                    "effects": "add_political_power = 50",
                    "ai_chance": "75",
                },
            ]

    events = []
    sel = [None]  # sel[0] = active _Ev

    # ── Autosave ─────────────────────────────────────────────────────
    _ev_autosave_path = autosave_path("event.json")

    def _ev_make_record():
        return _Ev()

    def _ev_save_state():
        """Persist current event list to autosave file."""
        try:
            text = json.dumps(event_autosave_records(events), indent=2)
            with open(_ev_autosave_path, "w", encoding="utf-8") as fp:
                fp.write(text)
        except (OSError, ValueError, TypeError) as exc:
            get_logger("event").debug("autosave failed: %s", exc, exc_info=True)

    def _ev_load_state():
        """Restore event list from autosave file if present."""
        if not os.path.isfile(_ev_autosave_path):
            return False
        try:
            with open(_ev_autosave_path, encoding="utf-8") as fp:
                data = json.load(fp)
        except OSError, json.JSONDecodeError, UnicodeDecodeError, ValueError:
            return False
        records = restore_event_autosave(data, _ev_make_record)
        if records is None:
            return False
        events[:] = records
        return True

    def _on_event_win_close():
        _ev_save_state()
        win.destroy()

    # ── Window ───────────────────────────────────────────────────────
    win = tk.Toplevel(app)
    preview_image_loader = TkImageLoader(win)
    win.title(tr("wizard.event.title", "Event Maker"))
    win.configure(bg=theme.BG_DARK)
    win.geometry("1320x820")
    win.resizable(True, True)
    grab_when_visible(win)
    win.protocol("WM_DELETE_WINDOW", _on_event_win_close)

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # INNER FUNCTIONS — all defined before any widget building
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    # ── GFX helpers ──────────────────────────────────────────────────
    def _get_active_dims():
        prof = app.app_config.event_dim_profiles
        active = app.app_config.event_dim_active_profile
        dims = prof.get(
            active, prof.get("vanilla", {"country": (210, 176), "news": (397, 165)})
        )
        cw, ch = dims.get("country", (210, 176))
        nw, nh = dims.get("news", (397, 165))
        return cw, ch, nw, nh

    def _find_gfx_file(gfx_name):
        if not gfx_name:
            return None
        if gfx_name in app.wiz_img_caches.event_gfx:
            return app.wiz_img_caches.event_gfx[gfx_name]
        path = None
        if app.index.loaded:
            # 1. Exact match from scanned sprites dict
            if gfx_name in app.index.sprites:
                path = app.index.sprites[gfx_name]
            else:
                ev_dir = os.path.join(
                    app.index.root or "",
                    app.app_config.path_event_pictures,
                )
                for prefix in ("GFX_report_event_", "GFX_news_event_", "GFX_"):
                    if gfx_name.startswith(prefix):
                        stem = gfx_name[len(prefix) :]
                        path = find_catalog_image(
                            app.index.graphics_catalog, ev_dir, stem
                        )
                        break
        app.wiz_img_caches.event_gfx[gfx_name] = path
        return path

    def _read_image_size(path):
        if path in app.wiz_img_caches.event_imgsize:
            return app.wiz_img_caches.event_imgsize[path]
        result = None
        try:
            with open(path, "rb") as f:
                magic = f.read(4)
            if magic == b"DDS ":
                with open(path, "rb") as f:
                    f.seek(12)
                    h = int.from_bytes(f.read(4), "little")
                    w = int.from_bytes(f.read(4), "little")
                result = w, h
            else:
                img = tk.PhotoImage(file=path)
                result = img.width(), img.height()
        except OSError, tk.TclError, ValueError, RuntimeError, AttributeError:
            pass
        app.wiz_img_caches.event_imgsize[path] = result
        return result

    # ── Preview scheduler (defined early so all callbacks can reference it) ──
    _prev_job: list[str | None] = [None]
    _prev_img_cache = {}  # (gfx_key, w, h) -> PhotoImage or None
    _prev_img_pending = set()

    def _schedule_preview(*_):
        if _prev_job[0]:
            win.after_cancel(_prev_job[0])
        _prev_job[0] = win.after(80, _render_preview)

    # ── Preview renderer (forward-references canvas widget, safe as lambda'd) ──
    def _render_preview():
        _prev_job[0] = None
        cv = cast("_PreviewCanvas", preview_cv)
        cv.delete("all")
        ev = sel[0]
        W = max(cv.winfo_width(), 420)
        H = max(cv.winfo_height(), 420)

        # ── empty state ──────────────────────────────────────────────
        if ev is None:
            cv.create_text(
                W // 2,
                H // 2,
                text=tr(
                    "event.empty_preview", "+ Create or select an event\nto see preview"
                ),
                fill=theme.TEXT_DIM,
                font=(theme.UI_FONT, 11, "italic"),
                justify="center",
            )
            return

        # ── authentic HOI4 colour palette ────────────────────────────
        # ── HOI4 in-game dark theme (matches Image 2 reference) ─────

        # ── layout ───────────────────────────────────────────────────
        is_news = ev.etype == "news_event"
        # news events are wider & shorter; country events taller
        BASE_W = 560 if is_news else 500
        BASE_H = 280 if is_news else 420
        PIC_H_B = 140 if is_news else 180  # base picture area height

        scale = min((W - 50) / BASE_W, (H - 60) / BASE_H, 1.2)
        ev_w = int(BASE_W * scale)
        ev_h = int(BASE_H * scale)
        pic_h = int(PIC_H_B * scale)

        x0 = (W - ev_w) // 2
        y0 = max(30, (H - ev_h - 30) // 2)

        # ── drop shadow ──────────────────────────────────────────────
        for off in (8, 5, 3):
            cv.create_rectangle(
                x0 + off,
                y0 + off,
                x0 + ev_w + off,
                y0 + ev_h + off,
                fill=theme.SHADOW,
                outline="",
            )

        # ── window background ────────────────────────────────────────
        cv.create_rectangle(
            x0,
            y0,
            x0 + ev_w,
            y0 + ev_h,
            fill=theme.GAME_EVENT_WIN_BG,
            outline=theme.GAME_EVENT_BORDER,
            width=2,
        )
        # inner bevel line
        cv.create_rectangle(
            x0 + 3,
            y0 + 3,
            x0 + ev_w - 3,
            y0 + ev_h - 3,
            fill="",
            outline=theme.GAME_EVENT_INNER,
            width=1,
        )

        # ── picture area ─────────────────────────────────────────────
        pic_y0 = y0 + 2
        pic_y1 = y0 + pic_h
        cv.create_rectangle(
            x0 + 2,
            pic_y0,
            x0 + ev_w - 2,
            pic_y1,
            fill=theme.GAME_EVENT_PIC_BG,
            outline="",
        )

        # ── Picture: load via PIL (supports DDS/TGA/PNG) ────────────────
        cx = x0 + ev_w // 2
        cy = (pic_y0 + pic_y1) // 2
        pic_w_px = ev_w - 4
        pic_h_px = pic_h - 4
        fpath = _find_gfx_file(ev.picture)
        cache_key = (ev.picture, pic_w_px, pic_h_px)
        pic_shown = False

        if cache_key in _prev_img_cache:
            cached = _prev_img_cache[cache_key]
            if cached is not None:
                cv._img_ref = cached
                cv.create_image(cx, cy, image=cached, anchor="center")
                pic_shown = True
            # else: already tried and failed, show placeholder

        elif fpath and cache_key not in _prev_img_pending:
            # Draw placeholder immediately, then load image in background
            def _decode_preview_image(item):
                path, wpw, wph = item
                if not PIL_OK:
                    return (
                        ("tk", path, wpw, wph)
                        if path.lower().endswith(".png")
                        else None
                    )

                def _decode(path_to_decode):
                    image_mod = cast(ModuleType, PILImage)
                    with image_mod.open(path_to_decode) as source:
                        pil = source.convert("RGBA")
                    rs = getattr(
                        image_mod, "LANCZOS", getattr(image_mod, "ANTIALIAS", 1)
                    )
                    pw, ph = pil.size
                    ratio = min(wpw / max(pw, 1), wph / max(ph, 1))
                    return pil.resize(
                        (max(1, int(pw * ratio)), max(1, int(ph * ratio))), rs
                    )

                try:
                    return ("pil", _decode(path))
                except OSError, ValueError, RuntimeError, AttributeError:
                    # PIL failed (e.g. unsupported DDS compression BC1/BC3)
                    # Try alternative: look for a PNG/TGA version of the same stem
                    if path:
                        stem2 = os.path.splitext(path)[0]
                        for alt_ext in (".png", ".tga", ".jpg"):
                            alt_path = stem2 + alt_ext
                            if not os.path.exists(alt_path):
                                # Try finding it via case-insensitive walk
                                folder = os.path.dirname(path)
                                base = os.path.basename(stem2).lower() + alt_ext
                                try:
                                    for fname in os.listdir(folder):
                                        if fname.lower() == base:
                                            alt_path = os.path.join(folder, fname)
                                            break
                                except OSError:
                                    pass
                            if os.path.exists(alt_path):
                                try:
                                    return ("pil", _decode(alt_path))
                                except (
                                    OSError,
                                    ValueError,
                                    RuntimeError,
                                    AttributeError,
                                ):
                                    pass
                return None

            def _realize_preview_image(decoded):
                kind, value, *dimensions = decoded
                if kind == "pil":
                    image_tk = cast(ModuleType, PILImageTk)
                    return image_tk.PhotoImage(value)
                wpw, wph = dimensions
                raw = tk.PhotoImage(file=value)
                sx = max(1, raw.width() // wpw)
                sy = max(1, raw.height() // wph)
                s = max(sx, sy)
                return raw.subsample(s) if s > 1 else raw

            wev_uid = ev.uid if hasattr(ev, "uid") else id(ev)

            def _show_preview(item, img_ref, key=cache_key, event_uid=wev_uid):
                _prev_img_pending.discard(key)
                _prev_img_cache[key] = img_ref
                # Re-render on main thread only if same event is still selected
                if (
                    sel[0]
                    and (sel[0].uid if hasattr(sel[0], "uid") else id(sel[0]))
                    == event_uid
                ):
                    _render_preview()

            _prev_img_pending.add(cache_key)
            preview_image_loader.submit(
                (fpath, pic_w_px, pic_h_px),
                _decode_preview_image,
                realizer=_realize_preview_image,
                apply=_show_preview,
            )

        if not pic_shown:
            # Placeholder — GFX key + expected dims
            cw2, ch2, nw2, nh2 = _get_active_dims()
            exp_w2, exp_h2 = (nw2, nh2) if is_news else (cw2, ch2)
            fs_gfx = max(7, int(8 * scale))
            pw = min(int(exp_w2 * scale * 0.55), ev_w - 24)
            ph = min(int(exp_h2 * scale * 0.55), pic_h - 20)
            bx0p, bx1p = cx - pw // 2, cx + pw // 2
            by0p, by1p = cy - ph // 2, cy + ph // 2
            cv.create_rectangle(
                bx0p,
                by0p,
                bx1p,
                by1p,
                fill="",
                outline=theme.GAME_EVENT_BADGE,
                dash=(4, 3),
                width=1,
            )
            gfx_short = ev.picture
            if len(gfx_short) > 36:
                gfx_short = gfx_short[:33] + "..."
            cv.create_text(
                cx,
                cy - int(8 * scale),
                text=f"[ {gfx_short} ]",
                fill=theme.GAME_EVENT_BADGE,
                font=(theme.MONO_FONT, fs_gfx),
                width=ev_w - 20,
            )
            cv.create_text(
                cx,
                cy + int(10 * scale),
                text=f"{exp_w2} × {exp_h2}",
                fill=theme.GAME_EVENT_INNER,
                font=(theme.MONO_FONT, max(6, fs_gfx - 1)),
            )

        # ── gold divider ─────────────────────────────────────────────
        cv.create_line(
            x0 + 1,
            pic_y1,
            x0 + ev_w - 1,
            pic_y1,
            fill=theme.GAME_EVENT_DIVIDER,
            width=2,
        )
        # thin inner highlight below divider
        cv.create_line(
            x0 + 1,
            pic_y1 + 2,
            x0 + ev_w - 1,
            pic_y1 + 2,
            fill=theme.GAME_EVENT_INNER,
            width=1,
        )

        # ── title+body section background ───────────────────────────
        cv.create_rectangle(
            x0 + 2,
            pic_y1 + 2,
            x0 + ev_w - 2,
            y0 + ev_h - 2,
            fill=theme.GAME_EVENT_BODY_BG,
            outline="",
        )

        # ── title ────────────────────────────────────────────────────
        fs_t = max(8, int(11 * scale))
        title_y = pic_y1 + int(7 * scale)
        cv.create_text(
            x0 + ev_w // 2,
            title_y,
            text=(ev.title_text or tr("event.preview.title", "Event Title")).upper(),
            fill=theme.GAME_TEXT_DIM,
            font=("Georgia", fs_t, "bold"),
            anchor="n",
            width=ev_w - 24,
        )

        # ── description ──────────────────────────────────────────────
        fs_d = max(7, int(9 * scale))
        desc_y = title_y + int(fs_t * 2.2 * scale)
        cv.create_text(
            x0 + 14,
            desc_y,
            text=ev.desc_text or tr("event.preview.description", "Event description."),
            fill=theme.GAME_TEXT,
            font=("Georgia", fs_d),
            anchor="nw",
            width=ev_w - 28,
            justify="left",
        )

        # ── options ──────────────────────────────────────────────────
        n_opts = max(1, len(ev.options))
        opt_h = int(26 * scale)
        gap = int(4 * scale)
        total_opts_h = n_opts * opt_h + (n_opts - 1) * gap
        opts_y = y0 + ev_h - total_opts_h - int(12 * scale)

        # separator above options
        cv.create_line(
            x0 + 8,
            opts_y - int(5 * scale),
            x0 + ev_w - 8,
            opts_y - int(5 * scale),
            fill=theme.GAME_EVENT_OPT_BORDER,
            width=1,
        )

        fs_o = max(7, int(9 * scale))
        for i, opt in enumerate(ev.options):
            oy = opts_y + i * (opt_h + gap)
            ox0 = x0 + 8
            ox1 = x0 + ev_w - 8
            # (no shadow — matches app theme)
            # button bg with gradient feel (two rects)
            cv.create_rectangle(
                ox0,
                oy,
                ox1,
                oy + opt_h,
                fill=theme.GAME_EVENT_OPT_BG,
                outline=theme.GAME_EVENT_OPT_BORDER,
                width=1,
            )
            # (no highlight line — matches app theme)
            label = opt.get("text") or opt.get("name", "Option")
            if len(label) > 50:
                label = label[:47] + "..."
            cv.create_text(
                (ox0 + ox1) // 2,
                oy + opt_h // 2,
                text=label,
                fill=theme.GAME_EVENT_OPT_TEXT,
                font=("Georgia", fs_o),
            )

        # ── type badge (top-left corner tab) ─────────────────────────
        badge = "NEWS EVENT" if is_news else "COUNTRY EVENT"
        badge_fg = theme.GAME_EVENT_BADGE
        badge_bg = theme.GAME_EVENT_WIN_BG
        fs_b = max(7, int(8 * scale))
        bpad = 6
        bw = len(badge) * int(6.5 * scale) + bpad * 2
        bh = 18
        bx0 = x0
        bx1 = x0 + bw
        by0 = y0 - bh
        by1 = y0
        cv.create_rectangle(
            bx0, by0, bx1, by1, fill=badge_bg, outline=theme.GAME_EVENT_BORDER, width=1
        )
        cv.create_text(
            bx0 + bw // 2,
            by0 + bh // 2,
            text=badge,
            fill=badge_fg,
            font=(theme.MONO_FONT, fs_b, "bold"),
        )

        # ── major badge (top-right) ───────────────────────────────────
        if ev.major:
            cv.create_text(
                x0 + ev_w - 6,
                y0 - bh // 2,
                text=tr("event.preview.major", "★  MAJOR EVENT"),
                fill=theme.GOLD,
                font=(theme.MONO_FONT, fs_b, "bold"),
                anchor="e",
            )

    def _refresh_list():
        for w in list_inner.winfo_children():
            w.destroy()
        filt = _ev_filter.get().strip().lower()
        visible_events = (
            [
                ev
                for ev in events
                if not filt
                or filt in ev.eid.lower()
                or filt in (ev.title_text or "").lower()
            ]
            if filt
            else events
        )
        for ev in visible_events:
            is_sel = sel[0] and sel[0].uid == ev.uid
            bg = theme.BG_CARD if is_sel else theme.BG_PANEL
            fr = tk.Frame(
                list_inner,
                bg=bg,
                highlightthickness=1,
                highlightbackground=theme.BORDER_G if is_sel else theme.BORDER,
            )
            fr.pack(fill="x", padx=4, pady=2)
            badge_col = theme.BLUE if ev.etype == "news_event" else theme.GREEN
            tk.Label(
                fr,
                text="N" if ev.etype == "news_event" else "C",
                bg=badge_col,
                fg=theme.BG_DARK,
                font=(theme.UI_FONT, 8, "bold"),
                width=2,
            ).pack(side="left")
            tk.Label(
                fr,
                text=ev.eid,
                bg=bg,
                fg=theme.TEXT if is_sel else theme.TEXT_DIM,
                font=(theme.UI_FONT, 9),
                anchor="w",
                cursor="hand2",
            ).pack(side="left", fill="x", expand=True, padx=4)
            for w in fr.winfo_children():
                w.bind("<Button-1>", lambda e, ev=ev: _select(ev))
            fr.bind("<Button-1>", lambda e, ev=ev: _select(ev))

    def _select(ev):
        sel[0] = ev
        _populate(ev)
        _refresh_list()
        _refresh_gfx_list()
        _schedule_preview()

    def _populate(ev):
        v_etype.set(ev.etype)
        v_eid.set(ev.eid)
        v_title_text.set(ev.title_text)
        v_desc_text.delete("1.0", "end")
        v_desc_text.insert("1.0", ev.desc_text)
        v_picture.set(ev.picture)
        v_major.set(ev.major)
        v_fire_once.set(ev.fire_once)
        v_triggered.set(ev.triggered)
        v_hidden.set(ev.hidden)
        v_mtth_d.set(ev.mtth_days)
        v_mtth_m.set(ev.mtth_months)
        t_trigger.delete("1.0", "end")
        t_trigger.insert("1.0", ev.trigger_code)
        t_immediate.delete("1.0", "end")
        t_immediate.insert("1.0", ev.immediate)
        _refresh_opts()

    def _apply_event():
        ev = sel[0]
        if not ev:
            return
        _prev_img_cache.clear()  # force image reload when picture key changes
        ev.etype = v_etype.get()
        ev.eid = v_eid.get().strip()
        ev.title_text = v_title_text.get().strip()
        ev.desc_text = v_desc_text.get("1.0", "end-1c").strip()
        ev.picture = v_picture.get().strip()
        ev.major = v_major.get()
        ev.fire_once = v_fire_once.get()
        ev.triggered = v_triggered.get()
        ev.hidden = v_hidden.get()
        ev.mtth_days = v_mtth_d.get().strip()
        ev.mtth_months = v_mtth_m.get().strip()
        ev.trigger_code = t_trigger.get("1.0", "end-1c").strip()
        ev.immediate = t_immediate.get("1.0", "end-1c").strip()
        _refresh_list()
        _render_preview()
        status_lbl.config(
            text=tr("event.status.applied", "  ✓  Applied {id}", id=ev.eid)
        )

    def _on_type_change():
        if sel[0]:
            sel[0].etype = v_etype.get()
        _refresh_gfx_list()
        _schedule_preview()

    # ── Options ──────────────────────────────────────────────────────
    def _refresh_opts():
        for w in opt_box.winfo_children():
            w.destroy()
        if not sel[0]:
            return
        for i, opt in enumerate(sel[0].options):
            _build_opt_row(opt_box, i, opt)

    def _open_effect_picker(target_text):
        """Open the shared effect picker, wired to this wizard's preview."""
        open_effect_picker(win, target_text, on_insert=_schedule_preview)

    def _open_trigger_picker(target_text):
        """Open the shared trigger picker, wired to this wizard's preview."""
        open_trigger_picker(win, target_text, on_insert=_schedule_preview)

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # BUILD UI — all functions defined above, safe to reference them now
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    # ── Top bar ──────────────────────────────────────────────────────
    topbar = tk.Frame(win, bg=theme.BG_DARK, height=44)
    topbar.pack(fill="x")
    topbar.pack_propagate(False)

    tk.Label(
        topbar,
        text=tr("wizard.event.header", "EVENT MAKER"),
        bg=theme.BG_DARK,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 11, "bold"),
        padx=12,
    ).pack(side="left")
    tk.Frame(topbar, bg=theme.BORDER_G, width=1, height=24).pack(
        side="left", padx=4, pady=10
    )

    status_lbl = tk.Label(
        topbar,
        text="",
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "italic"),
    )
    status_lbl.pack(side="right", padx=14)

    def _build_opt_row(parent, idx, opt):
        frm = tk.Frame(
            parent,
            bg=theme.BG_CARD,
            highlightthickness=1,
            highlightbackground=theme.BORDER_G,
        )
        frm.pack(fill="x", pady=2)
        hdr = tk.Frame(frm, bg=theme.BG_DARK)
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text=tr("event.option.header", "  Option {number}", number=idx + 1),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "bold"),
        ).pack(side="left")
        tk.Button(
            hdr,
            text="✕",
            command=lambda i=idx: _del_option(i),
            bg=theme.BG_DARK,
            fg=theme.RED,
            relief="flat",
            font=(theme.UI_FONT, 9),
            cursor="hand2",
            padx=4,
        ).pack(side="right")

        def _row(lbl, key, is_text=False, height=3):
            r = tk.Frame(frm, bg=theme.BG_CARD)
            r.pack(fill="x", padx=6, pady=2)
            tk.Label(
                r,
                text=lbl,
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
                width=10,
                anchor="w",
            ).pack(side="left")
            if is_text:
                t = tk.Text(
                    r,
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    insertbackground=theme.BLUE,
                    font=(theme.MONO_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER,
                    height=height,
                    wrap="none",
                )
                t.insert("1.0", opt.get(key, ""))
                t.pack(side="left", fill="x", expand=True, ipady=2)
                t.bind(
                    "<KeyRelease>",
                    lambda e, k=key, w=t: [
                        opt.update({k: w.get("1.0", "end-1c")}),
                        _schedule_preview(),
                    ],
                )
            else:
                sv = tk.StringVar(value=str(opt.get(key, "")))
                tk.Entry(
                    r,
                    textvariable=sv,
                    bg=theme.BG_DARK,
                    fg=theme.TEXT,
                    insertbackground=theme.BLUE,
                    font=(theme.UI_FONT, 9),
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground=theme.BORDER,
                ).pack(side="left", fill="x", expand=True, ipady=2)
                sv.trace_add(
                    "write",
                    lambda *a, k=key, v=sv: [
                        opt.update({k: v.get()}),
                        _schedule_preview(),
                    ],
                )

        _row(tr("event.option.name", "name:"), "name")
        _row(tr("event.option.text", "text:"), "text")
        # Effects row with picker button
        eff_hdr_r = tk.Frame(frm, bg=theme.BG_CARD)
        eff_hdr_r.pack(fill="x", padx=6, pady=(4, 0))
        tk.Label(
            eff_hdr_r,
            text="effects:",
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            width=10,
            anchor="w",
        ).pack(side="left")
        # Build effects textbox manually so we have a direct reference for the picker
        eff_text_r = tk.Frame(frm, bg=theme.BG_CARD)
        eff_text_r.pack(fill="x", padx=6, pady=(0, 2))
        tk.Label(
            eff_text_r,
            text="",
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8),
            width=10,
            anchor="w",
        ).pack(side="left")
        eff_t = tk.Text(
            eff_text_r,
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            height=3,
            wrap="none",
        )
        eff_t.insert("1.0", opt.get("effects", ""))
        eff_t.pack(side="left", fill="x", expand=True, ipady=2)
        eff_t.bind(
            "<KeyRelease>",
            lambda e, k="effects", w=eff_t: [
                opt.update({k: w.get("1.0", "end-1c")}),
                _schedule_preview(),
            ],
        )
        tk.Button(
            eff_hdr_r,
            text=tr("effect_picker.button_search", "Effect Picker"),
            bg=theme.BG_CARD,
            fg=theme.BLUE,
            relief="flat",
            font=(theme.UI_FONT, 8),
            cursor="hand2",
            padx=6,
            pady=1,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            command=lambda t=eff_t: _open_effect_picker(t),
        ).pack(side="right")
        _row(tr("event.option.ai_chance", "ai_chance:"), "ai_chance")

    def _add_option():
        if not sel[0]:
            return
        n = len(sel[0].options) + 1
        sel[0].options.append(
            {
                "name": f"{sel[0].eid}.{chr(96 + n)}",
                "text": f"Option {n}",
                "effects": "",
                "ai_chance": "1",
            }
        )
        _refresh_opts()
        _schedule_preview()

    def _del_option(idx):
        if not sel[0]:
            return
        if len(sel[0].options) <= 1:
            messagebox.showwarning(
                tr("event.dialog.options.title", "Options"),
                tr(
                    "event.dialog.options.body",
                    "An event must have at least one option.",
                ),
                parent=win,
            )
            return
        sel[0].options.pop(idx)
        _refresh_opts()
        _schedule_preview()

    # ── Output generation ─────────────────────────────────────────────
    # Renderers live in `_generators.py` so they can be unit-tested
    # headlessly (see issue #51 and docs/dev/wizards.md).
    def _render_event_txt(ev):
        return _generators.render_event_txt(ev)

    def _generate_all_txt():
        return _generators.generate_events_txt(collect_event_state(events))

    def _generate_yml():
        return _generators.generate_event_loc_yml(
            collect_event_state(events), loc_language=app.app_config.loc_language
        )

    # ── Top bar actions ───────────────────────────────────────────────
    def _new_event():
        ev = _Ev()
        events.append(ev)
        _select(ev)
        _refresh_list()
        status_lbl.config(
            text=tr("event.status.new", "  ✓  New event: {id}", id=ev.eid)
        )

    def _delete_event():
        if not sel[0]:
            return
        if not messagebox.askyesno(
            tr("common.delete", "Delete"),
            tr("event.dialog.delete.body", "Delete '{id}'?", id=sel[0].eid),
            parent=win,
        ):
            return
        events.remove(sel[0])
        sel[0] = None
        if events:
            _select(events[-1])
        else:
            preview_cv.delete("all")
        _refresh_list()

    def _export_txt():
        if not events:
            messagebox.showwarning(
                tr("dialog.export.title", "Export"),
                tr("event.dialog.no_events", "No events."),
                parent=win,
            )
            return
        path = filedialog.asksaveasfilename(
            parent=win,
            defaultextension=".txt",
            filetypes=[
                (tr("filetype.hoi4_events", "HOI4 Events"), "*.txt"),
                (tr("filetype.all", "All"), "*.*"),
            ],
            title=tr("filedialog.export_events", "Export Events .txt"),
        )
        if not path:
            return
        try:
            WorkspaceFiles().write_text(path, _generate_all_txt(), encoding="utf-8")
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            report_error(
                str(exc),
                exc,
                parent=win,
                title=tr("dialog.export_error.title", "Export Error"),
            )
            return
        status_lbl.config(
            text=tr(
                "event.status.exported",
                "  ✓  Exported {count} events",
                count=len(events),
            )
        )

    def _copy_yml():
        if not events:
            messagebox.showwarning(
                "YML", tr("event.dialog.no_events", "No events."), parent=win
            )
            return
        win.clipboard_clear()
        win.clipboard_append(_generate_yml())
        status_lbl.config(
            text=tr("common.status.loc_yml_copied", "  ok  Localisation YML copied!")
        )
        messagebox.showinfo(
            tr("event.dialog.copied.title", "Copied"),
            tr(
                "event.dialog.copied.body",
                "Localisation YML copied to clipboard.\n\nPaste into:\n"
                "  localisation/{directory}/{filename}",
                directory=app.app_config.loc_target.dirname(),
                filename=app.app_config.loc_target.filename("[modname]"),
            ),
            parent=win,
        )

    def _save_to_mod():
        if not events:
            messagebox.showwarning(
                tr("common.save", "Save"),
                tr("event.dialog.no_events_to_save", "No events to save."),
                parent=win,
            )
            return

        ns = sanitize_component(events[0].eid.split(".")[0], fallback="TAG")

        # ── Determine mod root and target files ───────────────────────────
        if app.edit_events_file:
            ev_file = app.edit_events_file
            mod_root = app.index.root or os.path.dirname(os.path.dirname(ev_file))
        else:
            mod_root = filedialog.askdirectory(
                parent=win,
                title=tr(
                    "filedialog.event_mod_root",
                    "Select MOD ROOT folder (events appended to events/<ns>.txt)",
                ),
            )
            if not mod_root:
                return
            ev_file = os.path.join(mod_root, "events", f"{ns}.txt")

        saved, warnings, errs = save_events(
            app.index,
            app.app_config,
            app,
            mod_root,
            ev_file,
            on_written=app.note_mod_file_written,
            ns=ns,
            events=events,
            render_event=_render_event_txt,
            render_yml=_generate_yml,
        )

        # ── Report ────────────────────────────────────────────────────────
        msg = format_save_summary(saved, warnings, errs)
        messagebox.showinfo(
            tr("dialog.saved_to_mod.title", "Saved to Mod"), msg, parent=win
        )
        if saved:
            status_lbl.config(
                text=tr("common.status.saved_to_mod", "  ok  Saved to mod")
            )

    def _browse_mod_events():
        if not app.index.loaded or not app.index.root:
            messagebox.showinfo(
                tr("dialog.no_mod_loaded.title", "No Mod Loaded"),
                tr(
                    "event.dialog.load_mod_to_browse",
                    "Load a mod first to browse existing events.",
                ),
                parent=win,
            )
            return
        ev_dir = os.path.join(app.index.root, "events")
        if not os.path.isdir(ev_dir):
            messagebox.showinfo(
                tr("dialog.not_found.title", "Not Found"),
                tr("event.dialog.no_events_dir", "No events/ directory found in mod."),
                parent=win,
            )
            return
        files = glob_script_paths(ev_dir)
        if not files:
            messagebox.showinfo(
                tr("dialog.no_files_found.title", "No Files Found"),
                tr("event.dialog.no_event_files", "No .txt files found in events/."),
                parent=win,
            )
            return

        dlg = tk.Toplevel(win)
        dlg.title(tr("event.browse.title", "Browse Mod Events"))
        dlg.configure(bg=theme.BG_DARK)
        dlg.geometry("520x440")
        dlg.resizable(True, True)
        grab_when_visible(dlg)
        tk.Label(
            dlg,
            text=tr("event.browser.header", "BROWSE MOD EVENTS"),
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11, "bold"),
            pady=8,
        ).pack(fill="x", padx=12)
        tk.Label(
            dlg,
            text=tr(
                "event.browser.description",
                "Select a file to import. Already-loaded events are preserved.",
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
        ).pack(fill="x", padx=12)
        tk.Frame(dlg, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(4, 0))

        frm = tk.Frame(dlg, bg=theme.BG_DARK)
        frm.pack(fill="both", expand=True, padx=10, pady=6)
        lb = make_scrolled_listbox(frm)
        for fp in files:
            lb.insert("end", f"  {os.path.basename(fp)}")

        def _do_import():
            sel = lb.curselection()
            if not sel:
                return
            fp = files[sel[0]]
            # Check for duplicate event IDs
            existing_ids = {ev.eid for ev in events}
            try:
                raw, encoding = read_file_with_encoding(fp)
                if raw is None or encoding is None:
                    raise OSError("event file could not be read")
                dupes = [
                    m.group(1)
                    for m in re.finditer(r"\bids?\s*=\s*([^\s{}#\n]+)", raw)
                    if m.group(1) in existing_ids
                ]
            except OSError, UnicodeDecodeError, ValueError:
                dupes = []
            if dupes:
                d_str = ", ".join(sorted(set(dupes))[:8])
                if not messagebox.askyesno(
                    tr("event.dialog.duplicate_ids.title", "Duplicate IDs"),
                    tr(
                        "event.dialog.duplicate_ids.body",
                        "These event IDs already exist:\n{ids}\n\n"
                        "Import anyway? (duplicates will be added as new entries)",
                        ids=d_str,
                    ),
                    parent=dlg,
                ):
                    return
            dlg.destroy()
            _import_txt(_path=fp)

        lb.bind("<Double-Button-1>", lambda e: _do_import())
        pack_action_footer(dlg, tr("common.import_file", "Import File"), _do_import)

    def _import_txt(_path=None):
        path = _path or filedialog.askopenfilename(
            parent=win,
            filetypes=[
                (tr("filetype.hoi4_events", "HOI4 Events"), "*.txt"),
                (tr("filetype.all", "All"), "*.*"),
            ],
            title=tr("filedialog.import_events", "Import HOI4 Events .txt"),
        )
        if not path:
            return
        try:
            raw, encoding = read_file_with_encoding(path)
            if raw is None or encoding is None:
                raise OSError("event file could not be read")
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            report_error(
                str(exc),
                exc,
                parent=win,
                title=tr("dialog.import_error.title", "Import Error"),
            )
            return

        # Same root fallback as Save to Mod: <mod>/events/<file>.txt.
        loc = read_localisation(
            app.index.root or os.path.dirname(os.path.dirname(path)),
            language=app.app_config.loc_language,
        )
        imported = build_event_import(raw, _Ev, loc=loc)
        if not imported:
            messagebox.showwarning(
                tr("dialog.import.title", "Import"),
                tr("event.dialog.no_events_found", "No events found."),
                parent=win,
            )
            return
        events.extend(imported)
        _select(imported[0])
        _refresh_list()
        status_lbl.config(
            text=tr(
                "event.status.imported",
                "  ✓  Imported {count} events",
                count=len(imported),
            )
        )

    def _show_tab(which):
        if which == "preview":
            gfx_panel.pack_forget()
            preview_panel.pack(fill="both", expand=True)
            tab_preview_btn.config(bg=theme.BORDER_G, fg=theme.TEXT)
            tab_gfx_btn.config(bg=theme.BG_DARK, fg=theme.TEXT_DIM)
        else:
            preview_panel.pack_forget()
            gfx_panel.pack(fill="both", expand=True)
            tab_gfx_btn.config(bg=theme.BORDER_G, fg=theme.TEXT)
            tab_preview_btn.config(bg=theme.BG_DARK, fg=theme.TEXT_DIM)

    def _open_event_gfx_browser():
        """Event picture browser — identical layout/behaviour to Ideas/Focus GFX browser."""
        ev_type = sel[0].etype if sel[0] else "country_event"

        # ── Resolve root folder ───────────────────────────────────────
        ev_root = None
        catalog = None
        if app.index.loaded and app.index.root:
            candidate = os.path.join(
                app.index.root,
                app.app_config.path_event_pictures,
            )
            if os.path.isdir(candidate):
                ev_root = candidate
                catalog = app.index.graphics_catalog
        if not ev_root:
            ev_root = filedialog.askdirectory(
                title=tr(
                    "filedialog.select_event_pictures",
                    "Select event pictures folder  (gfx/event_pictures/)",
                ),
                parent=win,
            )
            if not ev_root:
                return

        # ── Build folder list ─────────────────────────────────────────
        folders = browser_folders(ev_root, "[event_pictures]", catalog=catalog)
        if not folders:
            folders.append(("[selected folder]", ev_root))

        def _apply_picture(gfx):
            v_picture.set(gfx)
            _update_gfx_compat()
            _schedule_preview()

        open_folder_gfx_browser(
            win,
            title=tr(
                "gfx.browser.event_pictures_title", "GFX Browser  -  Event Pictures"
            ),
            folders=folders,
            collect_pairs=lambda folder_path, search: collect_image_pairs(
                folder_path,
                "GFX_news_event_" if ev_type == "news_event" else "GFX_report_event_",
                search=search,
                catalog=catalog,
            ),
            on_select=_apply_picture,
            label_prefixes=("GFX_report_event_",),
            image_size=(80, 70),
            preserve_aspect=True,
        )

    # BUILD UI body: three-pane layout + inline GFX grid + preview canvas

    def _tb_btn(lbl, cmd, fg=theme.TEXT):
        b = tk.Button(
            topbar,
            text=lbl,
            command=cmd,
            bg=theme.BG_CARD,
            fg=fg,
            activebackground=theme.BORDER_G,
            activeforeground=theme.TEXT,
            font=(theme.UI_FONT, 9),
            relief="flat",
            padx=9,
            pady=4,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        b.pack(side="left", padx=2, pady=6)
        return b

    _tb_btn(tr("event.new", "+ New"), _new_event, theme.GREEN)
    _tb_btn(tr("common.import_txt", "Import .txt"), _import_txt, theme.BLUE)
    if app.index.loaded:
        _tb_btn(tr("common.browse_mod", "Browse Mod"), _browse_mod_events, theme.BLUE)
    _tb_btn(tr("common.export_txt", "Export .txt"), _export_txt, theme.TEXT)
    _tb_btn(tr("common.copy_yml", "Copy .yml"), _copy_yml, theme.GOLD)
    _tb_btn(tr("common.save_to_mod", "Save to Mod"), _save_to_mod, theme.GREEN)
    _tb_btn(tr("common.delete", "Delete"), _delete_event, theme.RED)

    tk.Frame(win, bg=theme.BORDER_G, height=1).pack(fill="x")

    body = tk.Frame(win, bg=theme.BG_DARK)
    body.pack(fill="both", expand=True)

    # LEFT: event list
    left_frm = tk.Frame(body, bg=theme.BG_PANEL, width=200)
    left_frm.pack(side="left", fill="y")
    left_frm.pack_propagate(False)
    tk.Label(
        left_frm,
        text=tr("event.list_header", "  EVENTS"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        pady=6,
    ).pack(fill="x")
    tk.Frame(left_frm, bg=theme.BORDER, height=1).pack(fill="x")
    # ── Event search bar ────────────────────────────────────────────────
    _ev_filter = tk.StringVar()
    ev_search_row = tk.Frame(left_frm, bg=theme.BG_PANEL)
    ev_search_row.pack(fill="x", padx=4, pady=3)
    tk.Label(
        ev_search_row,
        text="🔍",
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left", padx=(2, 0))
    ev_filter_ent = tk.Entry(
        ev_search_row,
        textvariable=_ev_filter,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        relief="flat",
        font=(theme.UI_FONT, 9),
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    )
    ev_filter_ent.pack(side="left", fill="x", expand=True, ipady=3, padx=4)
    tk.Button(
        ev_search_row,
        text="✕",
        command=lambda: _ev_filter.set(""),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=2,
    ).pack(side="left")
    tk.Frame(left_frm, bg=theme.BORDER_G, height=1).pack(fill="x")

    list_cv = tk.Canvas(left_frm, bg=theme.BG_PANEL, highlightthickness=0)
    list_sb = ThemedScrollbar(left_frm, orient="vertical", command=list_cv.yview)
    list_inner = tk.Frame(list_cv, bg=theme.BG_PANEL)
    _list_win = list_cv.create_window((0, 0), window=list_inner, anchor="nw")
    list_cv.configure(yscrollcommand=list_sb.set)
    list_inner.bind(
        "<Configure>", lambda e: list_cv.configure(scrollregion=list_cv.bbox("all"))
    )
    list_cv.bind("<Configure>", lambda e: list_cv.itemconfig(_list_win, width=e.width))
    list_cv.bind(
        "<MouseWheel>",
        lambda e: list_cv.yview_scroll(int(-1 * (e.delta / 120)), "units"),
    )
    list_sb.pack(side="right", fill="y")
    list_cv.pack(side="left", fill="both", expand=True)
    _ev_filter.trace_add("write", lambda *_: _refresh_list())
    tk.Frame(body, bg=theme.BORDER_G, width=1).pack(side="left", fill="y")

    # MIDDLE: scrollable form
    mid_frm = tk.Frame(body, bg=theme.BG_PANEL, width=420)
    mid_frm.pack(side="left", fill="y")
    mid_frm.pack_propagate(False)
    tk.Label(
        mid_frm,
        text=tr("event.properties_header", "  EVENT PROPERTIES"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        pady=6,
    ).pack(fill="x")
    tk.Frame(mid_frm, bg=theme.BORDER, height=1).pack(fill="x")
    form_wrap = tk.Frame(mid_frm, bg=theme.BG_PANEL)
    form_wrap.pack(fill="both", expand=True)
    form_cv = tk.Canvas(form_wrap, bg=theme.BG_PANEL, highlightthickness=0)
    form_sb = ThemedScrollbar(form_wrap, orient="vertical", command=form_cv.yview)
    F = tk.Frame(form_cv, bg=theme.BG_PANEL)
    _fwid = form_cv.create_window((0, 0), window=F, anchor="nw")
    form_cv.configure(yscrollcommand=form_sb.set)
    F.bind("<Configure>", lambda e: form_cv.configure(scrollregion=form_cv.bbox("all")))
    form_cv.bind("<Configure>", lambda e: form_cv.itemconfig(_fwid, width=e.width))
    form_cv.bind(
        "<MouseWheel>",
        lambda e: form_cv.yview_scroll(int(-1 * (e.delta / 120)), "units"),
    )
    form_cv.pack(side="left", fill="both", expand=True)
    form_sb.pack(side="right", fill="y")
    tk.Frame(body, bg=theme.BORDER_G, width=1).pack(side="left", fill="y")

    # RIGHT: tab panel
    right_frm = tk.Frame(body, bg=theme.BG_DARK)
    right_frm.pack(side="left", fill="both", expand=True)

    tab_bar = tk.Frame(right_frm, bg=theme.BG_DARK)
    tab_bar.pack(fill="x")
    tab_preview_btn = tk.Button(
        tab_bar,
        text=tr("event.tab.live_preview", "  LIVE PREVIEW  "),
        bg=theme.BORDER_G,
        fg=theme.TEXT,
        font=(theme.UI_FONT, 9, "bold"),
        relief="flat",
        padx=10,
        pady=5,
        cursor="hand2",
        command=lambda: _show_tab("preview"),
    )
    tab_preview_btn.pack(side="left")
    tab_gfx_btn = tk.Button(
        tab_bar,
        text=tr("event.tab.gfx_picker", "  GFX PICKER  "),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        relief="flat",
        padx=10,
        pady=5,
        cursor="hand2",
        command=lambda: _show_tab("gfx"),
    )
    tab_gfx_btn.pack(side="left")
    tk.Frame(tab_bar, bg=theme.BORDER, height=1).pack(fill="x", side="bottom")

    # LIVE PREVIEW panel
    preview_panel = tk.Frame(right_frm, bg=theme.BG_DARK)
    tk.Label(
        preview_panel,
        text=tr("event.preview_hint", "  approximate in-game appearance"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 7, "italic"),
        pady=2,
    ).pack(fill="x")
    tk.Frame(preview_panel, bg=theme.BORDER, height=1).pack(fill="x")
    preview_cv = tk.Canvas(preview_panel, bg=theme.BG_DARK, highlightthickness=0)
    preview_cv.pack(fill="both", expand=True, padx=8, pady=8)
    preview_cv.bind("<Configure>", lambda e: _schedule_preview())

    # GFX PICKER panel — inline image-grid (same as Ideas/Focus browser)
    gfx_panel = tk.Frame(right_frm, bg=theme.BG_DARK)

    _gfx_hdr = tk.Frame(gfx_panel, bg=theme.BG_DARK)
    _gfx_hdr.pack(fill="x")
    tk.Label(
        _gfx_hdr,
        text=tr("event.picture_browser_header", "  EVENT PICTURE BROWSER"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9, "bold"),
        pady=6,
    ).pack(side="left")
    gfx_dim_lbl = tk.Label(
        _gfx_hdr,
        text="",
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "italic"),
        anchor="e",
        padx=8,
    )
    gfx_dim_lbl.pack(side="right")
    tk.Frame(gfx_panel, bg=theme.BORDER, height=1).pack(fill="x")

    _gfx_flt = tk.Frame(gfx_panel, bg=theme.BG_DARK)
    _gfx_flt.pack(fill="x", padx=8, pady=4)
    tk.Label(
        _gfx_flt,
        text=tr("common.filter", "Filter:"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 9),
    ).pack(side="left")
    v_gfx_search = tk.StringVar()
    tk.Entry(
        _gfx_flt,
        textvariable=v_gfx_search,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 10),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(side="left", padx=6, fill="x", expand=True, ipady=3)
    gfx_status_lbl = tk.Label(
        _gfx_flt,
        text=tr("event.gfx_load_hint", "load a mod or Browse GFX >"),
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
    )
    gfx_status_lbl.pack(side="right", padx=4)

    gfx_compat_lbl = tk.Label(
        gfx_panel,
        text="",
        bg=theme.BG_DARK,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
        anchor="w",
        padx=10,
    )
    gfx_compat_lbl.pack(fill="x")

    _gfx_selected = ""

    def _gfx_select_tile(item):
        nonlocal _gfx_selected
        gfx_key = item.key
        _gfx_selected = gfx_key
        _gfx_sel_lbl.config(text=gfx_key[-40:] if len(gfx_key) > 40 else gfx_key)
        _gfx_sel_btn.config(
            bg=theme.GREEN_BG, fg=theme.GREEN_PALE, cursor="hand2", state="normal"
        )
        # Live-update the preview immediately on every tile click
        v_picture.set(gfx_key)
        if sel[0]:
            sel[0].picture = gfx_key
        _update_gfx_compat(gfx_key)
        _schedule_preview()

    def _gfx_apply_sel():
        if _gfx_selected:
            v_picture.set(_gfx_selected)
            if sel[0]:
                sel[0].picture = _gfx_selected
            _update_gfx_compat(_gfx_selected)
            _schedule_preview()
            _show_tab("preview")

    def _gfx_tile_label(item):
        short = item.key
        for pfx in ("GFX_report_event_", "GFX_news_event_", "GFX_event_", "GFX_"):
            if short.startswith(pfx):
                short = short[len(pfx) :]
                break
        return (short[:16] + "...") if len(short) > 16 else short

    gfx_grid = VirtualThumbnailGrid(
        gfx_panel,
        image_size=(80, 70),
        preserve_aspect=True,
        label_text=_gfx_tile_label,
        on_select=_gfx_select_tile,
        on_activate=lambda _item: _gfx_apply_sel(),
    )
    gfx_grid.pack(fill="both", expand=True)

    _gfx_bot = tk.Frame(gfx_panel, bg=theme.BG_DARK)
    _gfx_bot.pack(fill="x", padx=8, pady=6)
    _gfx_sel_lbl = tk.Label(
        _gfx_bot, text="", bg=theme.BG_DARK, fg=theme.BLUE, font=(theme.UI_FONT, 9)
    )
    _gfx_sel_lbl.pack(side="left", padx=4)
    tk.Button(
        _gfx_bot,
        text=tr("gfx.browse_gfx", "Browse GFX >"),
        command=_open_event_gfx_browser,
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 9),
        cursor="hand2",
        padx=10,
        pady=4,
    ).pack(side="right", padx=4)
    _gfx_sel_btn = tk.Button(
        _gfx_bot,
        text=tr("common.select_arrow", "Select ->"),
        bg=theme.GREEN_BG_DIM,
        fg=theme.GREEN_DIM,
        relief="flat",
        font=(theme.UI_FONT, 10, "bold"),
        padx=14,
        pady=4,
        cursor="arrow",
        state="disabled",
    )
    _gfx_sel_btn.pack(side="right", padx=2)

    _gfx_sel_btn.config(command=_gfx_apply_sel)

    def _refresh_gfx_list(*_):
        ev_type = sel[0].etype if sel[0] else "country_event"
        cw, ch, nw, nh = _get_active_dims()
        pname = app.app_config.event_dim_active_profile
        if ev_type == "news_event":
            gfx_dim_lbl.config(
                text=tr(
                    "event.gfx.dims_news",
                    "news_event: {w}x{h}  profile: {profile}  GFX_news_event_*",
                    w=nw,
                    h=nh,
                    profile=pname,
                ),
                fg=theme.GREEN,
            )
        else:
            gfx_dim_lbl.config(
                text=tr(
                    "event.gfx.dims_country",
                    "country_event: {w}x{h}  profile: {profile}  GFX_report_event_*",
                    w=cw,
                    h=ch,
                    profile=pname,
                ),
                fg=theme.TEXT_DIM,
            )
        if app.index.loaded and app.index.root:
            ev_dir = os.path.join(
                app.index.root,
                app.app_config.path_event_pictures,
            )
            if os.path.isdir(ev_dir):
                prefix = (
                    "GFX_news_event_"
                    if ev_type == "news_event"
                    else "GFX_report_event_"
                )
                pairs = collect_image_pairs(
                    ev_dir,
                    prefix,
                    search=v_gfx_search.get(),
                    catalog=app.index.graphics_catalog,
                )
                gfx_grid.set_items(
                    [ThumbnailItem(key, path) for key, path in pairs],
                    selected_key=_gfx_selected,
                )
                gfx_status_lbl.config(
                    text=tr("gfx.icons_count", "{count} icons", count=len(pairs))
                )
                return
        gfx_status_lbl.config(
            text=tr("event.gfx_load_hint", "load a mod or Browse GFX >")
        )

    def _update_gfx_compat(gfx_name=None):
        if gfx_name is None:
            gfx_name = v_picture.get() if sel[0] else ""
        if not gfx_name:
            gfx_compat_lbl.config(text="", fg=theme.TEXT_DIM)
            return
        ev_type = sel[0].etype if sel[0] else "country_event"
        cw, ch, nw, nh = _get_active_dims()
        exp_w, exp_h = (cw, ch) if ev_type == "country_event" else (nw, nh)
        pname = app.app_config.event_dim_active_profile
        fpath = _find_gfx_file(gfx_name)
        if fpath:
            dims = _read_image_size(fpath)
            if dims:
                fw, fh = dims
                if fw == exp_w and fh == exp_h:
                    gfx_compat_lbl.config(
                        text=tr(
                            "event.gfx.compat_ok",
                            "  ok  {w}x{h} matches {profile} {type}",
                            w=fw,
                            h=fh,
                            profile=pname,
                            type=ev_type,
                        ),
                        fg=theme.GREEN,
                    )
                else:
                    gfx_compat_lbl.config(
                        text=tr(
                            "event.gfx.compat_size_mismatch",
                            "  warn  {w}x{h} expected {expected_w}x{expected_h} "
                            "({profile})",
                            w=fw,
                            h=fh,
                            expected_w=exp_w,
                            expected_h=exp_h,
                            profile=pname,
                        ),
                        fg=theme.ORANGE,
                    )
                return
        is_r = gfx_name.startswith("GFX_report_event_")
        is_n = gfx_name.startswith("GFX_news_event_")
        prefix_ok = tr(
            "event.gfx.compat_prefix_ok",
            "  ok  correct prefix (expected {w}x{h})",
            w=exp_w,
            h=exp_h,
        )
        load_mod = tr(
            "event.gfx.compat_load_mod",
            "  load mod to validate ({w}x{h})",
            w=exp_w,
            h=exp_h,
        )
        if ev_type == "country_event":
            if is_r:
                gfx_compat_lbl.config(text=prefix_ok, fg=theme.GREEN)
            elif is_n:
                gfx_compat_lbl.config(
                    text=tr(
                        "event.gfx.compat_news_prefix",
                        "  warn  GFX_news_event_* is for news_event",
                    ),
                    fg=theme.ORANGE,
                )
            else:
                gfx_compat_lbl.config(text=load_mod, fg=theme.TEXT_DIM)
        else:
            if is_n:
                gfx_compat_lbl.config(text=prefix_ok, fg=theme.GREEN)
            elif is_r:
                gfx_compat_lbl.config(
                    text=tr(
                        "event.gfx.compat_report_prefix",
                        "  warn  GFX_report_event_* is for country_event",
                    ),
                    fg=theme.ORANGE,
                )
            else:
                gfx_compat_lbl.config(text=load_mod, fg=theme.TEXT_DIM)

    v_gfx_search.trace_add("write", lambda *_: _safe_after(win, 300, _refresh_gfx_list))

    def _hsep():
        tk.Frame(F, bg=theme.BORDER, height=1).pack(fill="x", padx=6, pady=4)

    def _sec(text):
        tk.Label(
            F,
            text=f"  {text}",
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "bold"),
            pady=3,
        ).pack(fill="x")

    def _lbl(text):
        tk.Label(
            F,
            text=text,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 7, "italic"),
            anchor="w",
            padx=10,
        ).pack(fill="x")

    def _entry_var(label, default=""):
        if label:
            tk.Label(
                F,
                text=label,
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
                anchor="w",
            ).pack(fill="x", padx=8, pady=(3, 0))
        sv = tk.StringVar(value=default)
        tk.Entry(
            F,
            textvariable=sv,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.UI_FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
        ).pack(fill="x", padx=8, ipady=3, pady=(0, 1))
        sv.trace_add("write", _schedule_preview)
        return sv

    def _textbox(label, height=3):
        if label:
            tk.Label(
                F,
                text=label,
                bg=theme.BG_PANEL,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8),
                anchor="w",
            ).pack(fill="x", padx=8, pady=(3, 0))
        t = tk.Text(
            F,
            bg=theme.BG_CARD,
            fg=theme.TEXT,
            insertbackground=theme.BLUE,
            font=(theme.MONO_FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            height=height,
            wrap="word",
        )
        t.pack(fill="x", padx=8, pady=(0, 2))
        t.bind("<KeyRelease>", _schedule_preview)
        return t

    # ── Type ──────────────────────────────────────────────────────
    _sec(tr("event.section.type", "TYPE"))
    type_row = tk.Frame(F, bg=theme.BG_PANEL)
    type_row.pack(fill="x", padx=8, pady=2)
    v_etype = tk.StringVar(value="country_event")
    for val, lbl in [
        ("country_event", tr("event.type.country_event", "Country Event")),
        ("news_event", tr("event.type.news_event", "News Event")),
    ]:
        tk.Radiobutton(
            type_row,
            text=lbl,
            variable=v_etype,
            value=val,
            bg=theme.BG_PANEL,
            fg=theme.TEXT,
            selectcolor=theme.BG_DARK,
            activebackground=theme.BG_PANEL,
            font=(theme.UI_FONT, 9),
            command=_on_type_change,
        ).pack(side="left", padx=8)
    v_etype.trace_add(
        "write", _schedule_preview
    )  # safe: _schedule_preview defined above

    # ── Identity ──────────────────────────────────────────────────
    _hsep()
    _sec(tr("event.section.identity", "IDENTITY"))
    v_eid = _entry_var(
        tr("event.field.event_id", "Event ID  (namespace.number):"), "my_namespace.1"
    )
    v_title_text = _entry_var(
        tr("event.field.title_text", "Title text  (shown in preview):"),
        "My Event Title",
    )

    _lbl(tr("event.field.description", "  Description:"))
    v_desc_text = _textbox("", height=4)

    # ── Picture ───────────────────────────────────────────────────
    _hsep()
    _sec(tr("event.section.picture", "PICTURE"))
    pic_row = tk.Frame(F, bg=theme.BG_PANEL)
    pic_row.pack(fill="x", padx=8, pady=2)
    tk.Label(
        pic_row,
        text=tr("event.field.gfx_key", "GFX key:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
    ).pack(side="left")
    v_picture = tk.StringVar(value="GFX_report_event_generic_handshake")
    tk.Entry(
        pic_row,
        textvariable=v_picture,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 9),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER,
    ).pack(side="left", fill="x", expand=True, ipady=2, padx=(4, 4))
    tk.Button(
        pic_row,
        text=tr("gfx.browse_gfx", "Browse GFX >"),
        command=_open_event_gfx_browser,
        bg=theme.BG_CARD,
        fg=theme.TEXT_DIM,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
    ).pack(side="right")
    v_picture.trace_add("write", _schedule_preview)
    _lbl(tr("event.hint.browse_gfx", "  Click 'Browse GFX' to open the image browser"))

    # ── Flags ─────────────────────────────────────────────────────
    _hsep()
    _sec(tr("event.section.flags", "FLAGS"))
    v_major = tk.BooleanVar(value=False)
    v_fire_once = tk.BooleanVar(value=False)
    v_triggered = tk.BooleanVar(value=True)
    v_hidden = tk.BooleanVar(value=False)
    flags_row = tk.Frame(F, bg=theme.BG_PANEL)
    flags_row.pack(fill="x", padx=8)
    for v, lbl in [
        (v_major, "major"),
        (v_fire_once, "fire_only_once"),
        (v_triggered, "is_triggered_only"),
        (v_hidden, "hidden"),
    ]:
        tk.Checkbutton(
            flags_row,
            text=lbl,
            variable=v,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_DIM,
            selectcolor=theme.BG_DARK,
            activebackground=theme.BG_PANEL,
            font=(theme.UI_FONT, 8),
            cursor="hand2",
        ).pack(anchor="w")
        v.trace_add("write", _schedule_preview)

    # ── MTTH ──────────────────────────────────────────────────────
    _hsep()
    _sec(
        tr(
            "event.section.mtth",
            "MEAN TIME TO HAPPEN  (leave blank for is_triggered_only)",
        )
    )
    mtth_row = tk.Frame(F, bg=theme.BG_PANEL)
    mtth_row.pack(fill="x", padx=8, pady=2)
    tk.Label(
        mtth_row,
        text=tr("event.field.days", "days:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        width=7,
    ).pack(side="left")
    v_mtth_d = tk.StringVar()
    tk.Entry(
        mtth_row,
        textvariable=v_mtth_d,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 9),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER,
        width=6,
    ).pack(side="left", ipady=2, padx=(0, 10))
    tk.Label(
        mtth_row,
        text=tr("event.field.months", "months:"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8),
        width=8,
    ).pack(side="left")
    v_mtth_m = tk.StringVar()
    tk.Entry(
        mtth_row,
        textvariable=v_mtth_m,
        bg=theme.BG_CARD,
        fg=theme.TEXT,
        insertbackground=theme.BLUE,
        font=(theme.UI_FONT, 9),
        relief="flat",
        highlightthickness=1,
        highlightbackground=theme.BORDER,
        width=6,
    ).pack(side="left", ipady=2)
    v_mtth_d.trace_add("write", _schedule_preview)
    v_mtth_m.trace_add("write", _schedule_preview)

    # ── Trigger / Immediate ───────────────────────────────────────
    _hsep()
    _sec(
        tr(
            "event.section.trigger",
            "TRIGGER  (raw HOI4 - leave blank if is_triggered_only)",
        )
    )
    t_trigger = _textbox("", height=3)
    tk.Button(
        F,
        text=tr("trigger_picker.button", "+ Insert trigger"),
        bg=theme.BG_CARD,
        fg=theme.BLUE,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
        pady=1,
        highlightthickness=1,
        highlightbackground=theme.BORDER,
        command=lambda: _open_trigger_picker(t_trigger),
    ).pack(anchor="e", padx=8, pady=(0, 2))
    _hsep()
    imm_hdr = tk.Frame(F, bg=theme.BG_PANEL)
    imm_hdr.pack(fill="x", padx=8, pady=(4, 0))
    tk.Label(
        imm_hdr,
        text=tr("event.section.immediate_effects", "IMMEDIATE EFFECTS  (optional)"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
    ).pack(side="left")
    tk.Button(
        imm_hdr,
        text=tr("effect_picker.button_search", "Effect Picker"),
        bg=theme.BG_CARD,
        fg=theme.BLUE,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
        pady=1,
        highlightthickness=1,
        highlightbackground=theme.BORDER,
        command=lambda: _open_effect_picker(t_immediate),
    ).pack(side="right")
    t_immediate = _textbox("", height=3)

    # ── Options ───────────────────────────────────────────────────
    _hsep()
    opt_hdr = tk.Frame(F, bg=theme.BG_PANEL)
    opt_hdr.pack(fill="x", padx=8, pady=2)
    tk.Label(
        opt_hdr,
        text=tr("event.section.options", "OPTIONS"),
        bg=theme.BG_PANEL,
        fg=theme.TEXT_DIM,
        font=(theme.UI_FONT, 8, "bold"),
    ).pack(side="left")
    tk.Button(
        opt_hdr,
        text=tr("event.add_option", "+ Add Option"),
        command=_add_option,
        bg=theme.BG_CARD,
        fg=theme.GREEN,
        relief="flat",
        font=(theme.UI_FONT, 8),
        cursor="hand2",
        padx=6,
        pady=2,
        highlightthickness=1,
        highlightbackground=theme.BORDER,
    ).pack(side="right")
    opt_box = tk.Frame(F, bg=theme.BG_PANEL)
    opt_box.pack(fill="x", padx=6, pady=4)

    # ── Apply button ──────────────────────────────────────────────
    _hsep()
    tk.Button(
        F,
        text=tr("common.apply_changes", "Apply Changes"),
        command=_apply_event,
        bg=theme.BG_CARD,
        fg=theme.GREEN,
        font=(theme.UI_FONT, 10, "bold"),
        relief="flat",
        pady=5,
        cursor="hand2",
        highlightthickness=1,
        highlightbackground=theme.BORDER_G,
    ).pack(fill="x", padx=8, pady=(0, 12))

    # ── Init ─────────────────────────────────────────────────────
    _refresh_gfx_list()
    # Restore autosave if available, otherwise create one blank event
    if _ev_load_state() and events:
        _select(events[0])
        _refresh_list()
    else:
        _new_event()
    _show_tab("preview")
    win.after(50, _schedule_preview)  # wait for canvas to get real dimensions
