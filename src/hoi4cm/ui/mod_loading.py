"""Mod loading + Millennium Dawn detection glue.

Extracted from the monolith as a mixin; the methods keep operating on ``App``
state via ``self`` (so behaviour is identical). ``_apply_md_visibility`` stays
in the monolith because it rebinds the module-global ``EFFECT_CATS`` — the
methods here call it via ``self``.
"""

import os
import re
import tkinter as tk
from collections.abc import Mapping
from tkinter import filedialog, messagebox
from typing import TYPE_CHECKING, Any, cast

from hoi4cm.core import (
    convert_newlines,
    default_hoi4_mod_dir,
    newline_style,
    read_file_with_encoding,
    tr,
)
from hoi4cm.core.app_config import AppConfig
from hoi4cm.core.config import CONFIG_PATH
from hoi4cm.core.logger import add_error, get_logger
from hoi4cm.core.paths import separate_line_append
from hoi4cm.mod import find_loc_files, notifying_workspace_files
from hoi4cm.mod.discovery import script_paths
from hoi4cm.mod.index import ModIndex
from hoi4cm.ui import theme
from hoi4cm.ui.canvas_renderer import FocusCanvasBundle
from hoi4cm.ui.chrome_style import ThemedScrollbar
from hoi4cm.ui.error_report import report_error
from hoi4cm.ui.lifecycle import ApplicationLifecycle, TkOwner
from hoi4cm.ui.sprite_images import SpriteImageCache
from hoi4cm.ui.tasks import make_progress, progress_modal, run_bg
from hoi4cm.ui.widgets import grab_when_visible
from hoi4cm.wizards._shared import WizardImageCaches

log = get_logger("mod_loading")

# Alias used by the moved methods (matches the monolith's alias).
_default_hoi4_mod_dir = default_hoi4_mod_dir


def _basename(path: str) -> str:
    return os.path.basename(path.strip())


def format_mod_label(base: str, targets: Mapping[str, str]) -> str:
    """Append edit targets to the stored base, without parsing the label."""
    parts = []
    ideas = _basename(targets.get("ideas", ""))
    if ideas:
        parts.append(tr("edit_targets.short.ideas", "ideas: {file}", file=ideas))
    events = _basename(targets.get("events", ""))
    if events:
        parts.append(tr("edit_targets.short.events", "events: {file}", file=events))
    focus = _basename(targets.get("focus", ""))
    if focus:
        parts.append(tr("edit_targets.short.focus", "focus: {file}", file=focus))
    loc = _basename(targets.get("loc", ""))
    if loc:
        parts.append(tr("edit_targets.short.loc", "loc: {file}", file=loc))
    sloc = _basename(targets.get("sloc", ""))
    if sloc:
        parts.append(tr("edit_targets.short.sloc", "sloc: {file}", file=sloc))
    if not parts:
        return base
    suffix = tr("status.edit_targets", "  |  edit: {parts}", parts="  +  ".join(parts))
    return base + suffix


# Write targets the wizards read from the app. Every one is a file path.
EDIT_TARGET_PATH_ATTRS = (
    "edit_ideas_file",
    "edit_events_file",
    "edit_focus_file",
    "edit_decisions_file",
    "edit_decisions_cat_file",
    "edit_loc_file",
    "edit_scripted_loc_file",
)


def _inside(path: str, root: str) -> bool:
    real_root = os.path.realpath(root)
    try:
        return os.path.commonpath([os.path.realpath(path), real_root]) == real_root
    except ValueError:  # different drives
        return False


def retain_edit_targets(
    targets: Mapping[str, str], previous_root: str | None, new_root: str
) -> dict[str, str]:
    """Return the edit targets that stay valid after loading ``new_root``.

    Reloading the same root keeps everything. Otherwise a path survives only
    if it resolves inside the new root, and the event namespace is cleared.
    """
    kept = dict(targets)
    if previous_root and os.path.realpath(previous_root) == os.path.realpath(new_root):
        return kept
    for attr in EDIT_TARGET_PATH_ATTRS:
        if kept.get(attr) and not _inside(kept[attr], new_root):
            kept[attr] = ""
    kept["edit_events_ns"] = ""
    return kept


class ModLoadingMixin:
    """Mod picking/scanning, post-load prompt and MD additional-income setup."""

    _mod_lbl: tk.Label
    _mod_label_base: str
    _mod_details: str
    cv: tk.Canvas
    _focus_bundles: dict[int, FocusCanvasBundle]
    _mod_image_resource_registered: bool
    _config_write_warned: bool
    _lifecycle: ApplicationLifecycle | None
    app_config: AppConfig
    index: ModIndex
    images: SpriteImageCache
    wiz_img_caches: WizardImageCaches
    edit_ideas_file: str
    edit_events_file: str
    edit_events_ns: str
    edit_focus_file: str
    edit_decisions_file: str
    edit_decisions_cat_file: str
    edit_loc_file: str
    edit_scripted_loc_file: str

    if TYPE_CHECKING:

        def _schedule_validation(self) -> None: ...

    def _warn_config_write_failed(self) -> None:
        """Show a one-time-per-session warning when a config write fails."""
        if self._config_write_warned:
            return
        self._config_write_warned = True
        messagebox.showwarning(
            tr("settings.save_failed.title", "Settings Not Saved"),
            tr(
                "settings.save_failed.body",
                "Could not save settings to {path}. Changes will be lost "
                "when the app closes.",
                path=CONFIG_PATH,
            ),
            parent=cast(Any, self),
        )

    def _drop_stale_edit_targets(self, previous_root: str | None, root: str) -> None:
        """Forget wizard write targets that belong to the previously loaded mod."""
        current = {
            attr: getattr(self, attr, "")
            for attr in (*EDIT_TARGET_PATH_ATTRS, "edit_events_ns")
        }
        for attr, value in retain_edit_targets(current, previous_root, root).items():
            setattr(self, attr, value)

    def _load_mod_path(self, root):
        """Load a mod directly from a known path (used by Recent Mods menu)."""
        if not root or not os.path.isdir(root):
            report_error(
                tr(
                    "dialog.mod_not_found.body",
                    "The folder no longer exists:\n{path}",
                    path=root,
                ),
                parent=self,
                title=tr("dialog.mod_not_found.title", "Mod Not Found"),
            )
            # Remove stale entry
            if root in self.app_config.recent_mods:
                self.app_config.recent_mods.remove(root)
                if not cast(Any, self).save_user_config():
                    self._warn_config_write_failed()
            return
        # Reuse _load_mod flow by temporarily monkeypatching the dialog
        orig = __import__("tkinter.filedialog", fromlist=["askdirectory"]).askdirectory
        import tkinter.filedialog as _fd

        _fd.askdirectory = lambda **kw: root
        try:
            self._load_mod()
        finally:
            _fd.askdirectory = orig

    def _load_mod(self):
        lifecycle = self._lifecycle
        if lifecycle is not None and not lifecycle.accepting:
            return
        _hoi4_mod_dir = _default_hoi4_mod_dir()
        _custom = self.app_config.custom_mod_path
        _init_dir = (
            _custom
            if _custom and os.path.isdir(_custom)
            else (
                _hoi4_mod_dir
                if os.path.isdir(_hoi4_mod_dir)
                else os.path.expanduser("~")
            )
        )
        root = filedialog.askdirectory(
            title=tr(
                "filedialog.select_mod_root",
                "Select Mod Root Folder (contains common/, events/, gfx/, ... )",
            ),
            initialdir=_init_dir,
        )
        if not root:
            return

        settings = self.app_config.scan_settings(use_cache=self.index.use_cache)
        candidate = self.index.new_scan_candidate(settings)
        if lifecycle is not None:
            lifecycle.begin("mod")
        pw = progress_modal(
            cast(Any, self),
            tr("mod.loading.title", "Loading Mod..."),
            cancellable=True,
        )
        remove_modal_resource = (
            lifecycle.add_resource(pw.close) if lifecycle is not None else lambda: None
        )
        if lifecycle is not None and not self._mod_image_resource_registered:
            self._mod_image_resource_registered = True

            def _clear_sprite_images() -> None:
                self.images.clear()

            lifecycle.add_resource(_clear_sprite_images)

        def progress(i, total, label):
            pw.set_text(
                tr(
                    "mod.loading.step",
                    "Step {step}/{total}: {label}",
                    step=i,
                    total=total,
                    label=label,
                )
            )
            pw.set_fraction(i / total if total else 1.0)

        report_progress = make_progress(cast(Any, self), progress, scope="mod")
        cancelled = pw.cancelled

        def cleanup():
            pw.close()
            remove_modal_resource()

        def worker():
            return candidate.scan(
                root,
                settings,
                progress_cb=report_progress,
                cancelled=cancelled,
            )

        def on_loaded(scanned):
            # Cancel can land during the last step or after the worker returns.
            if scanned is None or pw.cancelled.is_set():
                return
            evicted_images = self.images.clear()
            previous_root = self.index.root
            self.index.adopt_scan(candidate)
            self._drop_stale_edit_targets(previous_root, root)
            remove_evicted_resource = (
                lifecycle.add_resource(evicted_images.clear)
                if lifecycle is not None
                else lambda: None
            )
            try:
                if root in self.app_config.recent_mods:
                    self.app_config.recent_mods.remove(root)
                self.app_config.recent_mods.insert(0, root)
                self.app_config.recent_mods = self.app_config.recent_mods[:8]
                if not cast(Any, self).save_user_config():
                    self._warn_config_write_failed()
                self._on_mod_loaded(root)
            finally:
                evicted_images.clear()
                remove_evicted_resource()

        run_bg(cast(Any, self), worker, on_loaded, scope="mod", on_finally=cleanup)

    def _on_mod_loaded(self, root):
        host = cast(Any, self)
        mod_name = os.path.basename(root)
        md_badge = "  ⚡MD" if self.index.is_md else ""
        # The counts and edit targets live in the label's tooltip (#540).
        self._mod_label_base = f"📂 {mod_name}{md_badge}"
        self._mod_details = self.index.summary().replace("  •  ", "\n")
        self._mod_lbl.config(
            text=self._mod_label_base,
            fg=theme.PURPLE if self.index.is_md else theme.GREEN,
        )
        tip = getattr(self, "_mod_tip", None)
        if tip is not None:
            tip.text = self._mod_details
        host._apply_md_visibility()
        self._refresh_mod_dropdowns()
        host._update_statusbar()
        # Invalidate all focus draw caches so mod images render on next frame
        host._invalidate_canvas_images()
        host._reclaim_focus_bundles(set())
        self.cv.delete("focus")
        host._redraw_now()
        # Clear all wizard image caches so new mod GFX loads fresh. The live
        # caches are owned by the App (see hoi4cm.wizards._shared).
        self.wiz_img_caches.clear()
        # Load first sprite as a quick PIL sanity check
        test_names = list(self.index.sprites.keys())[:1]
        for tn in test_names:
            self.images.get_image(self.index.sprites, tn)

        sampled_items = list(self.index.sprites.items())[:50]
        missing_items = [(k, p) for k, p in sampled_items if not os.path.exists(p)]
        if missing_items:
            _lines = []
            for _k, _p in missing_items[:5]:
                _lines.append(f"  {_k}\n    path: {_p}")
            _more = (
                f" (+ {len(missing_items) - 5} more)" if len(missing_items) > 5 else ""
            )
            disk_note = "\n\n" + tr(
                "mod.loaded.missing_textures",
                "WARNING: {missing}/{total} sampled textures not on disk{more}\n"
                "This is likely a missing asset in the mod, not a tool error.\n"
                "Missing GFX entries:\n{entries}",
                missing=len(missing_items),
                total=len(sampled_items),
                more=_more,
                entries="\n".join(_lines),
            )
        else:
            disk_note = ""
        err_note = ""
        if self.images.errors:
            err_note = (
                "\n\n"
                + tr("mod.loaded.image_errors", "Image errors (first 3):")
                + "\n"
                + "\n".join(self.images.errors[:3])
            )
        scan_problems = []
        if self.index.failed_steps:
            scan_problems.append(
                tr(
                    "mod.loaded.failed_steps",
                    "Scan steps that failed: {steps}",
                    steps=", ".join(self.index.failed_steps),
                )
            )
        if self.index.unparsable_files:
            scan_problems.append(
                tr(
                    "mod.loaded.unparsable_files",
                    "Files that could not be parsed ({count}, first 3):\n{paths}",
                    count=len(self.index.unparsable_files),
                    paths="\n".join(self.index.unparsable_files[:3]),
                )
            )
        if scan_problems:
            scan_note = "\n".join(scan_problems)
            err_note += "\n\n" + scan_note
            add_error(scan_note)
        problems = (disk_note + err_note).strip()
        if problems:
            messagebox.showwarning(
                tr("dialog.mod_loaded.title", "Mod Loaded"),
                tr(
                    "dialog.mod_loaded.problems",
                    "Mod: {mod}\n\nProblems found while loading:\n{problems}",
                    mod=mod_name,
                    problems=problems,
                ),
            )
        else:
            # A clean load reports in the status bar, not a modal (#536).
            host._hint(
                tr(
                    "hint.mod_loaded",
                    "Loaded {mod}. Hover the mod name for its contents.",
                    mod=mod_name,
                )
            )
        try:
            self._schedule_validation()
        except Exception as ex:
            log.exception("validation after mod load failed")
            add_error(f"Validation after mod load failed: {ex}")
        # Prompt user to pick edit targets for ideas/events files
        lifecycle = self._lifecycle
        if lifecycle is None:
            cast(Any, self).after(150, self._show_post_load_prompt)
        else:
            lifecycle.after(
                cast(TkOwner, self),
                150,
                self._show_post_load_prompt,
                token=lifecycle.token("mod"),
            )

    def _show_post_load_prompt(self):
        """Dialog to pick which existing ideas/events files to append new content to."""
        if not (self.index.loaded and self.index.root):
            messagebox.showinfo(
                tr("dialog.no_mod.title", "No Mod"),
                tr("dialog.no_mod.body", "Please load a mod first."),
                parent=cast(Any, self),  # type: ignore[arg-type]
            )
            return
        root = self.index.root
        ideas_dir = os.path.join(root, "common", "ideas")
        events_dir = os.path.join(root, "events")
        idea_files = [
            os.path.basename(path)
            for path in script_paths(ideas_dir, ignore_errors=True)
        ]
        event_files = [
            os.path.basename(path)
            for path in script_paths(events_dir, ignore_errors=True)
        ]

        dlg = tk.Toplevel(cast(Any, self))  # type: ignore[arg-type]
        dlg.title(tr("edit_targets.title", "Set Edit Targets"))
        dlg.configure(bg=theme.BG_DARK)
        # Cap height to screen height - 80px so the dialog always fits
        _sh = dlg.winfo_screenheight()
        dlg.geometry(f"640x{min(700, _sh - 80)}")
        dlg.resizable(True, True)
        grab_when_visible(dlg)

        # ── Header (pinned, not scrolled) ─────────────────────────────────
        tk.Label(
            dlg,
            text=tr("edit_targets.header", "  SET EDIT TARGETS"),
            bg=theme.BG_DARK,
            fg=theme.TEXT,
            font=(theme.UI_FONT, 11, "bold"),
            pady=10,
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            dlg,
            text=tr(
                "edit_targets.description",
                "  Choose which existing files new content will be appended to.\n"
                "  New content is always placed at the END of the file - "
                "nothing existing is changed.",
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 9),
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=10)
        tk.Frame(dlg, bg=theme.BORDER_G, height=1).pack(fill="x", pady=(6, 0))

        # ── Bottom bar (packed BEFORE scrollable body so it's always visible) ──
        tk.Frame(dlg, bg=theme.BORDER_G, height=1).pack(fill="x", side="bottom")
        bot = tk.Frame(dlg, bg=theme.BG_DARK)
        bot.pack(fill="x", padx=14, pady=10, side="bottom")

        # ── Scrollable body ────────────────────────────────────────────────
        _body_outer = tk.Frame(dlg, bg=theme.BG_DARK)
        _body_outer.pack(fill="both", expand=True)
        _body_vsb = ThemedScrollbar(_body_outer, orient="vertical")
        _body_vsb.pack(side="right", fill="y")
        _body_cv = tk.Canvas(
            _body_outer,
            bg=theme.BG_DARK,
            highlightthickness=0,
            yscrollcommand=_body_vsb.set,
        )
        _body_cv.pack(side="left", fill="both", expand=True)
        _body_vsb.config(command=_body_cv.yview)
        body = tk.Frame(_body_cv, bg=theme.BG_DARK)
        _body_win = _body_cv.create_window((0, 0), window=body, anchor="nw")

        def _body_configure(e):
            _body_cv.configure(scrollregion=_body_cv.bbox("all"))

        def _body_width(e):
            _body_cv.itemconfig(_body_win, width=e.width)

        body.bind("<Configure>", _body_configure)
        _body_cv.bind("<Configure>", _body_width)

        def _on_mousewheel(e):
            # Only scroll outer canvas if the event widget is NOT a Listbox
            if not isinstance(e.widget, tk.Listbox):
                try:
                    delta = int(-1 * (e.delta / 120))
                except Exception:
                    delta = 0
                _body_cv.yview_scroll(delta, "units")

        dlg.bind_all("<MouseWheel>", _on_mousewheel)
        dlg.bind(
            "<Destroy>",
            lambda e: dlg.unbind_all("<MouseWheel>") if e.widget is dlg else None,
        )

        # inner padding frame so content isn't flush against the canvas edge
        body_pad = tk.Frame(body, bg=theme.BG_DARK)
        body_pad.pack(fill="both", expand=True, padx=14, pady=10)
        body = body_pad  # sections use this as their parent

        ideas_path_var = tk.StringVar(value=self.edit_ideas_file)
        events_path_var = tk.StringVar(value=self.edit_events_file)
        focus_path_var = tk.StringVar(value=self.edit_focus_file)
        loc_path_var = tk.StringVar(value=self.edit_loc_file)
        scripted_loc_path_var = tk.StringVar(value=self.edit_scripted_loc_file)

        txt_filetypes = (
            (tr("filetype.hoi4_txt", "HOI4 txt"), "*.txt"),
            (tr("filetype.all", "All"), "*.*"),
        )

        def _make_section(
            parent,
            title,
            path_var,
            file_list,
            browse_dir,
            browse_title,
            browse_ftypes=txt_filetypes,
        ):
            """Build a section with entry + browse + quick-pick listbox."""
            tk.Label(
                parent,
                text=title,
                bg=theme.BG_DARK,
                fg=theme.TEXT,
                font=(theme.UI_FONT, 9, "bold"),
                anchor="w",
            ).pack(fill="x", pady=(10, 2))
            row = tk.Frame(parent, bg=theme.BG_DARK)
            row.pack(fill="x")
            ent = tk.Entry(
                row,
                textvariable=path_var,
                bg=theme.BG_CARD,
                fg=theme.TEXT,
                insertbackground=theme.BLUE,
                font=(theme.MONO_FONT, 9),
                relief="flat",
                highlightthickness=1,
                highlightbackground=theme.BORDER_G,
            )
            ent.pack(side="left", fill="x", expand=True, ipady=3, padx=(0, 4))

            def _browse(pv=path_var, bd=browse_dir, bt=browse_title, ft=browse_ftypes):
                p = filedialog.askopenfilename(
                    parent=dlg,
                    title=bt,
                    initialdir=bd if os.path.isdir(bd) else root,
                    filetypes=ft,
                )
                if p:
                    pv.set(p)

            tk.Button(
                row,
                text=tr("common.browse", "Browse"),
                command=_browse,
                bg=theme.BG_CARD,
                fg=theme.TEXT_DIM,
                relief="flat",
                font=(theme.UI_FONT, 9),
                cursor="hand2",
                padx=8,
                pady=3,
            ).pack(side="right")
            if file_list:
                tk.Label(
                    parent,
                    text=tr(
                        "edit_targets.quick_pick",
                        "  Quick-pick (double-click to select):",
                    ),
                    bg=theme.BG_DARK,
                    fg=theme.TEXT_DIM,
                    font=(theme.UI_FONT, 8, "italic"),
                    anchor="w",
                ).pack(fill="x", pady=(4, 0))
                lbf = tk.Frame(parent, bg=theme.BG_DARK)
                lbf.pack(fill="x")
                lb = tk.Listbox(
                    lbf,
                    bg=theme.BG_CARD,
                    fg=theme.TEXT_DIM,
                    selectbackground=theme.SEL_BG,
                    selectforeground=theme.TEXT,
                    font=(theme.MONO_FONT, 9),
                    height=min(4, len(file_list)),
                    relief="flat",
                    bd=0,
                    highlightthickness=1,
                    highlightbackground=theme.BORDER_G,
                    activestyle="none",
                )
                sb = ThemedScrollbar(lbf, orient="vertical", command=lb.yview)
                lb.configure(yscrollcommand=sb.set)
                sb.pack(side="right", fill="y")
                lb.pack(side="left", fill="x", expand=True)
                for f in file_list:
                    lb.insert("end", "  " + f)
                # Highlight current selection if it matches
                try:
                    cur = os.path.relpath(path_var.get(), browse_dir)
                except ValueError:
                    cur = os.path.basename(path_var.get())
                for i, f in enumerate(file_list):
                    if f == cur:
                        lb.selection_set(i)
                        lb.see(i)
                        break

                def _pick(evt, fl=file_list, bd=browse_dir, pv=path_var):
                    s = lb.curselection()
                    if s:
                        pv.set(os.path.join(bd, fl[s[0]]))

                lb.bind("<<ListboxSelect>>", _pick)
            # Show "none set" hint if empty
            hint_var = tk.StringVar()

            def _update_hint(*_):
                v = path_var.get().strip()
                if v and os.path.isfile(v):
                    hint_var.set("  ✓  " + os.path.basename(v))
                elif v:
                    hint_var.set(
                        tr(
                            "edit_targets.file_not_found",
                            "  WARNING: File not found - new file will be created",
                        )
                    )
                else:
                    hint_var.set(
                        tr(
                            "edit_targets.leave_blank",
                            "  -  Leave blank to create a new file on save",
                        )
                    )

            path_var.trace_add("write", _update_hint)
            _update_hint()
            tk.Label(
                parent,
                textvariable=hint_var,
                bg=theme.BG_DARK,
                fg=theme.TEXT_DIM,
                font=(theme.UI_FONT, 8, "italic"),
                anchor="w",
            ).pack(fill="x")

        _make_section(
            body,
            tr(
                "edit_targets.ideas_file",
                "Ideas / National Spirits file  (new spirits appended at end):",
            ),
            ideas_path_var,
            idea_files,
            ideas_dir,
            tr("filedialog.select_ideas_txt", "Select Ideas .txt file"),
        )
        tk.Frame(body, bg=theme.BORDER, height=1).pack(fill="x", pady=6)
        _make_section(
            body,
            tr(
                "edit_targets.events_file",
                "Events file  (new events appended at end, existing content "
                "untouched):",
            ),
            events_path_var,
            event_files,
            events_dir,
            tr("filedialog.select_events_txt", "Select Events .txt file"),
        )

        tk.Frame(body, bg=theme.BORDER, height=1).pack(fill="x", pady=6)

        # ── auto-detect national_focus files in the mod ───────────────
        focus_files = []
        focus_dir = ""
        if self.index.root and os.path.isdir(self.index.root):
            _fd = os.path.join(self.index.root, "common", "national_focus")
            if os.path.isdir(_fd):
                focus_dir = _fd
                focus_files = [
                    os.path.basename(path)
                    for path in script_paths(
                        _fd, case_sensitive=False, ignore_errors=True
                    )
                ]

        _make_section(
            body,
            tr(
                "edit_targets.focus_file",
                "Focus Tree file  (overwritten in-place on Export):",
            ),
            focus_path_var,
            focus_files,
            focus_dir or (self.index.root or ""),
            tr(
                "filedialog.select_national_focus_txt",
                "Select national_focus .txt file",
            ),
        )

        tk.Frame(body, bg=theme.BORDER, height=1).pack(fill="x", pady=6)

        # ── auto-detect loc files in the mod ──────────────────────────
        loc_files = []
        loc_dir = ""
        if self.index.root and os.path.isdir(self.index.root):
            loc_dir = self.index.root
            loc_files = [
                os.path.relpath(path, self.index.root)
                for path in find_loc_files(
                    self.index.root, language=self.app_config.loc_language
                )
            ]

        _make_section(
            body,
            tr(
                "edit_targets.loc_file",
                "Localisation file  (new {language} entries appended at end):",
                language=self.app_config.loc_target.display_name,
            ),
            loc_path_var,
            loc_files,
            loc_dir or (self.index.root or ""),
            tr("filedialog.select_localisation_yml", "Select localisation .yml file"),
            browse_ftypes=(
                (tr("filetype.yml_localisation", "YML localisation"), "*.yml"),
                (tr("filetype.all", "All"), "*.*"),
            ),
        )

        tk.Frame(body, bg=theme.BORDER, height=1).pack(fill="x", pady=6)

        # ── auto-detect scripted_localisation files ───────────────────
        sloc_files = []
        sloc_dir = ""
        if self.index.root and os.path.isdir(self.index.root):
            _sld = os.path.join(self.index.root, "common", "scripted_localisation")
            if os.path.isdir(_sld):
                sloc_dir = _sld
                sloc_files = [
                    os.path.basename(path)
                    for path in script_paths(
                        _sld, case_sensitive=False, ignore_errors=True
                    )
                ]

        _make_section(
            body,
            tr(
                "edit_targets.scripted_loc_file",
                "Scripted Localisation file  (new defined_text blocks appended):",
            ),
            scripted_loc_path_var,
            sloc_files,
            sloc_dir or (self.index.root or ""),
            tr(
                "filedialog.select_scripted_localisation_txt",
                "Select scripted_localisation .txt file",
            ),
            browse_ftypes=txt_filetypes,
        )

        # ── Bottom bar buttons (bot frame already created above the scroll area) ──
        tk.Label(
            bot,
            text=tr(
                "edit_targets.footer_hint",
                "You can change these any time via Set Edit Targets in the toolbar.",
            ),
            bg=theme.BG_DARK,
            fg=theme.TEXT_DIM,
            font=(theme.UI_FONT, 8, "italic"),
        ).pack(side="left")

        def _skip():
            dlg.grab_release()
            dlg.destroy()

        dlg.bind("<Escape>", lambda _event: _skip())

        def _confirm():
            self.edit_ideas_file = ideas_path_var.get().strip()
            self.edit_events_file = events_path_var.get().strip()
            self.edit_focus_file = focus_path_var.get().strip()
            self.edit_loc_file = loc_path_var.get().strip()
            self.edit_scripted_loc_file = scripted_loc_path_var.get().strip()
            # Auto-detect namespace from events file
            self.edit_events_ns = ""
            if self.edit_events_file and os.path.isfile(self.edit_events_file):
                try:
                    raw, encoding = read_file_with_encoding(self.edit_events_file)
                    if raw is None or encoding is None:
                        raise OSError("events file could not be read")
                    m = re.search(r"add_namespace\s*=\s*(\S+)", raw[:4096])
                    self.edit_events_ns = (
                        m.group(1).strip()
                        if m
                        else os.path.splitext(os.path.basename(self.edit_events_file))[
                            0
                        ]
                    )
                except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
                    log.exception(
                        "could not read events file %s", self.edit_events_file
                    )
                    add_error(
                        f"Could not read events file {self.edit_events_file}: {exc}"
                    )
            # Stored base, not a split of the label: "edit:" is translated.
            if hasattr(self, "_mod_lbl"):
                base = getattr(self, "_mod_label_base", None)
                if not isinstance(base, str):
                    base = str(self._mod_lbl.cget("text"))
                    self._mod_label_base = base
                self._mod_lbl.config(text=base)
                tip = getattr(self, "_mod_tip", None)
                if tip is not None:
                    tip.text = format_mod_label(
                        getattr(self, "_mod_details", ""),
                        {
                            "ideas": self.edit_ideas_file,
                            "events": self.edit_events_file,
                            "focus": self.edit_focus_file,
                            "loc": self.edit_loc_file,
                            "sloc": self.edit_scripted_loc_file,
                        },
                    ).replace("  |  ", "\n")
            dlg.grab_release()
            dlg.destroy()

        tk.Button(
            bot,
            text=tr("common.skip", "Skip"),
            command=_skip,
            bg=theme.BG_CARD,
            fg=theme.TEXT_DIM,
            relief="flat",
            font=(theme.UI_FONT, 10),
            cursor="hand2",
            padx=12,
            pady=5,
        ).pack(side="right", padx=4)
        tk.Button(
            bot,
            text=tr("common.confirm", "Confirm"),
            command=_confirm,
            bg=theme.GREEN_BG,
            fg=theme.GREEN_PALE,
            relief="flat",
            font=(theme.UI_FONT, 10, "bold"),
            cursor="hand2",
            padx=16,
            pady=5,
        ).pack(side="right")

    def _refresh_mod_dropdowns(self):
        """Update all dynamic dropdowns that depend on mod data."""
        # Rebuild effect cards if open (they may have mod-aware dropdowns).
        host = cast(Any, self)
        if host.selected:
            host._refresh_effects(force=True)

    def _apply_md_additional_income(
        self, idea_id, variable_name, amount, tooltip_key, formula_type="fixed"
    ):
        """
        Execute the full 5-step MD Additional Income workflow automatically:
        1. Edit 00_money_system.txt → insert into calculate_additional_income_rate
        2. Edit money_scripted_localization.txt → append defined_text block
        3. Edit the configured-language MD_money localisation file and append
           to ADDITIONAL_INCOME_REVENUES_TOOLTIP
        Returns (list_of_saved_paths, list_of_errors)
        """
        saved, errs = [], []

        if not self.index.root or not self.index.loaded:
            errs.append("No mod loaded — load your mod first via File → Load Mod.")
            return saved, errs

        if not self.index.is_md:
            errs.append("MD mode is disabled; enable it in Settings first.")
            return saved, errs

        # Re-scan money files in case they weren't found on initial scan
        self.index.rescan_md_money(self.app_config.loc_language)

        # Every step below rewrites a file the user already has. Route them
        # through the atomic writer so a mid-write failure can't leave a
        # truncated money-system script behind.
        wf = notifying_workspace_files(
            self.index,
            self.index.root,
            cast(Any, self).note_mod_file_written,
        )

        # ── Step 1: 00_money_system.txt ──────────────────────────────
        money_sys = self.index.md_money_system_file
        if not money_sys:
            money_sys = os.path.join(
                self.index.root, "common", "scripted_effects", "00_money_system.txt"
            )
        if os.path.isfile(money_sys):
            try:
                sys_text, sys_encoding = read_file_with_encoding(money_sys)
                if sys_text is None or sys_encoding is None:
                    raise OSError("money system file could not be read")
                # Check if already present
                if (
                    f"has_idea = {idea_id}" in sys_text
                    and f"{variable_name}" in sys_text
                ):
                    saved.append(
                        f"00_money_system.txt — already contains "
                        f"'{idea_id}' entry (skipped)"
                    )
                else:
                    # Build the inner set/multiply lines based on formula type
                    if formula_type == "gdp_pct":
                        set_lines = (
                            f"\t\tset_variable = {{ {variable_name} = gdp_total }}\n"
                            f"\t\tmultiply_variable = "
                            f"{{ {variable_name} = {amount} }}\n"
                        )
                    elif formula_type == "population":
                        set_lines = (
                            f"\t\tset_variable = "
                            f"{{ {variable_name} = population_total }}\n"
                            f"\t\tmultiply_variable = "
                            f"{{ {variable_name} = {amount} }}\n"
                        )
                    else:  # fixed
                        set_lines = (
                            f"\t\tset_variable = {{ {variable_name} = {amount} }}\n"
                        )
                    inject_block = (
                        f"\n\tif = {{\n"
                        f"\t\tlimit = {{ has_idea = {idea_id} }}\n"
                        f"{set_lines}"
                        f"\t\tadd_to_variable = "
                        f"{{ additional_income_rate = {variable_name} }}\n"
                        f"\t}}"
                    )

                    # Find calculate_additional_income_rate block
                    m = re.search(
                        r"calculate_additional_income_rate\s*=\s*\{", sys_text
                    )
                    if m:
                        # Find its closing brace
                        depth = 0
                        i = m.end() - 1
                        while i < len(sys_text):
                            if sys_text[i] == "{":
                                depth += 1
                            elif sys_text[i] == "}":
                                depth -= 1
                                if depth == 0:
                                    break
                            i += 1
                        # Insert before closing brace (no extra tab before it)
                        inserted = convert_newlines(
                            inject_block + "\n", newline_style(sys_text)
                        )
                        sys_text = sys_text[:i] + inserted + sys_text[i:]
                        wf.write_text(money_sys, sys_text, encoding=sys_encoding)
                        rel = os.path.relpath(money_sys, self.index.root)
                        saved.append(
                            f"✅ {rel}  — injected '{idea_id}' into "
                            f"calculate_additional_income_rate"
                        )
                    else:
                        errs.append(
                            f"⚠ Could not find "
                            f"'calculate_additional_income_rate' in "
                            f"{os.path.basename(money_sys)}. Insert manually."
                        )
            except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
                errs.append(f"❌ 00_money_system.txt: {exc}")
        else:
            errs.append(
                "⚠ 00_money_system.txt not found at expected path. Insert manually:\n"
                "  common/scripted_effects/00_money_system.txt → "
                "calculate_additional_income_rate"
            )

        # ── Step 2: money_scripted_localization.txt ───────────────────
        selected_sloc = bool(self.index.md_money_scripted_loc_file)
        sloc = self.index.md_money_scripted_loc_file
        if not selected_sloc:
            sloc_dir = os.path.join(self.index.root, "common", "scripted_localisation")
            try:
                os.makedirs(sloc_dir, exist_ok=True)
            except OSError:
                pass
            sloc = os.path.join(sloc_dir, "money_scripted_localization.txt")
        try:
            existing_sloc = ""
            sloc_encoding = "utf-8"
            sloc_exists = os.path.isfile(sloc)
            if selected_sloc and not sloc_exists:
                raise OSError("selected scripted localisation file no longer exists")
            if sloc_exists:
                existing_sloc, sloc_encoding = read_file_with_encoding(sloc)
                if existing_sloc is None or sloc_encoding is None:
                    raise OSError("scripted localisation file could not be read")
            summary_name = f"additional_income_summary_{idea_id}"
            if summary_name in existing_sloc:
                saved.append(
                    f"money_scripted_localization.txt — "
                    f"'{summary_name}' already present (skipped)"
                )
            else:
                defined_text = (
                    f"\ndefined_text = {{\n"
                    f"\tname = {summary_name}\n"
                    f"\ttext = {{\n"
                    f"\t\ttrigger = {{ has_idea = {idea_id} }}\n"
                    f'\t\tlocalization_key = "{tooltip_key}"\n'
                    f"\t}}\n"
                    f"}}\n"
                )
                wf.append_text(sloc, defined_text, encoding=sloc_encoding)
                rel = os.path.relpath(sloc, self.index.root)
                saved.append(f"✅ {rel}  — appended '{summary_name}'")
        except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
            errs.append(f"❌ money_scripted_localization.txt: {exc}")

        # ── Step 3: configured-language MD_money localisation ────────
        loc_target = self.app_config.loc_target
        yml_name = loc_target.filename("MD_money")
        selected_yml = bool(self.index.md_money_yml_file)
        yml = self.index.md_money_yml_file
        if not selected_yml:
            yml_dir = os.path.join(
                self.index.root, "localisation", loc_target.dirname()
            )
            try:
                os.makedirs(yml_dir, exist_ok=True)
            except OSError:
                pass
            yml = os.path.join(yml_dir, yml_name)
        try:
            summary_token = f"[additional_income_summary_{idea_id}]"
            tooltip_loc_key = "ADDITIONAL_INCOME_REVENUES_TOOLTIP"
            yml_text = ""
            yml_encoding = "utf-8-sig"
            yml_exists = os.path.isfile(yml)
            if selected_yml and not yml_exists:
                raise OSError("selected localisation file no longer exists")
            if yml_exists:
                yml_text, yml_encoding = read_file_with_encoding(yml)
                if yml_text is None or yml_encoding is None:
                    raise OSError("localisation file could not be read")
            if summary_token in yml_text:
                saved.append(
                    f"{yml_name} — '{summary_token}' already present (skipped)"
                )
            else:
                # Find ADDITIONAL_INCOME_REVENUES_TOOLTIP and append token
                # before the closing quote

                pattern = re.compile(
                    r"(" + re.escape(tooltip_loc_key) + r'(?::\d*)?\s*")(.*?)(")',
                    re.DOTALL,
                )
                m2 = pattern.search(yml_text)
                if m2:
                    new_yml = (
                        yml_text[: m2.start(3)]
                        + f"\\n{summary_token}"
                        + yml_text[m2.start(3) :]
                    )
                    wf.write_text(yml, new_yml, encoding=yml_encoding)
                    rel = os.path.relpath(yml, self.index.root)
                    saved.append(
                        f"✅ {rel}  — appended '{summary_token}' to {tooltip_loc_key}"
                    )
                else:
                    # Key not found — append as new entry at end of file
                    entry = f' {tooltip_loc_key}: "{summary_token}\\n"\n'
                    if not yml_text:
                        entry = loc_target.header() + "\n" + entry
                    wf.append_text(
                        yml,
                        separate_line_append(yml_text, entry),
                        encoding=yml_encoding,
                    )
                    rel = os.path.relpath(yml, self.index.root)
                    saved.append(
                        f"✅ {rel}  — appended new '{tooltip_loc_key}' entry "
                        f"(key not found, added at end)"
                    )
        except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
            errs.append(f"❌ {yml_name}: {exc}")

        return saved, errs
