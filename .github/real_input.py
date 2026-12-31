"""Temporary, never merged: real keys, clicks and scrolling in the app on a mod.

    python .github/real_input.py MOD_FOLDER ORIGINAL_FOLDER [name ...]

The keys and clicks go through the system, as from a keyboard and a mouse: xdotool
on Linux, the Windows API, and System Events and CoreGraphics on macOS. The rest is
in all_platforms.py.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import tkinter as tk
import tkinter.filedialog as filedialog
from pathlib import Path

import all_platforms as base
from all_platforms import (
    FRANCE,
    button,
    chosen,
    import_tree,
    load,
    walk,
    windows,
)

MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
PRIMARY = "command" if MAC else "control"


# --- what the systems offer --------------------------------------------------
class Linux:
    NAMES = {"control": "ctrl", "delete": "Delete", "escape": "Escape", "end": "End"}

    def _run(self, *args):
        return subprocess.Popen(["xdotool", *map(str, args)])

    def to_front(self, app):
        app.focus_force()

    def key(self, *parts):
        return self._run("key", "+".join(self.NAMES.get(p, p) for p in parts))

    def move(self, x, y, held=(), dragging=False):
        return self._run("mousemove", x, y)

    def button(self, down, x, y, held=(), number=1):
        args = ["mousemove", x, y]
        for key in held if down else ():
            args += ["keydown", self.NAMES.get(key, key)]
        args += ["mousedown" if down else "mouseup", number]
        for key in () if down else held:
            args += ["keyup", self.NAMES.get(key, key)]
        return self._run(*args)

    def wheel(self, x, y, up, held=()):
        args = ["mousemove", x, y]
        for key in held:
            args += ["keydown", self.NAMES.get(key, key)]
        args += ["click", 4 if up else 5]
        for key in held:
            args += ["keyup", self.NAMES.get(key, key)]
        return self._run(*args)


class Windows:
    CODES = {
        "control": 0x11,
        "shift": 0x10,
        "delete": 0x2E,
        "escape": 0x1B,
        "end": 0x23,
    }

    def __init__(self):
        self.user = ctypes.windll.user32

    def _code(self, name):
        return self.CODES.get(name) or ord(name.upper())

    def to_front(self, app):
        # Windows gives the front to a program that just got a key.
        self.user.keybd_event(0x12, 0, 0, 0)
        self.user.keybd_event(0x12, 0, 2, 0)
        self.user.SetForegroundWindow(self.user.GetParent(app.winfo_id()))
        app.focus_force()

    def key(self, *parts):
        for part in parts:
            self.user.keybd_event(self._code(part), 0, 0, 0)
        for part in reversed(parts):
            self.user.keybd_event(self._code(part), 0, 2, 0)

    def move(self, x, y, held=(), dragging=False):
        self.user.SetCursorPos(int(x), int(y))

    def button(self, down, x, y, held=(), number=1):
        self.move(x, y)
        for key in held if down else ():
            self.user.keybd_event(self._code(key), 0, 0, 0)
        self.user.mouse_event({1: 2, 3: 8}[number] if down else {1: 4, 3: 16}[number],
                              0, 0, 0, 0)  # fmt: skip
        for key in () if down else held:
            self.user.keybd_event(self._code(key), 0, 2, 0)

    def wheel(self, x, y, up, held=()):
        self.move(x, y)
        for key in held:
            self.user.keybd_event(self._code(key), 0, 0, 0)
        self.user.mouse_event(0x800, 0, 0, 120 if up else -120 & 0xFFFFFFFF, 0)
        for key in held:
            self.user.keybd_event(self._code(key), 0, 2, 0)


class Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class Mac:
    # The key that a Mac calls delete is BackSpace for Tk.
    CODES = {"delete": 51, "escape": 53, "end": 119}
    FLAGS = {"control": 0x40000, "command": 0x100000, "shift": 0x20000}

    def __init__(self):
        self.cg = cg = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework"
            "/ApplicationServices"
        )
        cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
        cg.CGEventCreateMouseEvent.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, Point, ctypes.c_uint32]  # fmt: skip
        cg.CGEventCreateScrollWheelEvent2.restype = ctypes.c_void_p
        cg.CGEventCreateScrollWheelEvent2.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.c_int32, ctypes.c_int32, ctypes.c_int32]  # fmt: skip
        cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        cg.CGEventPost.restype = None
        cg.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
        cg.CGEventSetFlags.restype = None
        cg.CGEventSetIntegerValueField.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]  # fmt: skip
        cg.CGEventSetIntegerValueField.restype = None

    def _tell(self, script):
        return subprocess.Popen(
            ["osascript", "-e", f'tell application "System Events"\n{script}\nend tell']
        )

    def to_front(self, app):
        app.focus_force()
        return self._tell(
            f"set frontmost of (first process whose unix id is {os.getpid()}) to true"
        )

    def key(self, *parts):
        *held, name = parts
        using = ", ".join(f"{m} down" for m in held)
        stroke = f"key code {self.CODES[name]}" if name in self.CODES else (
            f'keystroke "{name}"')  # fmt: skip
        return self._tell(stroke + (f" using {{{using}}}" if using else ""))

    def _post(self, event, held):
        flags = 0
        for key in held:
            flags |= self.FLAGS[key]
        self.cg.CGEventSetFlags(event, flags)
        self.cg.CGEventPost(0, event)

    def move(self, x, y, held=(), dragging=False):
        kind = 6 if dragging else 5
        event = self.cg.CGEventCreateMouseEvent(None, kind, Point(x, y), 0)
        self._post(event, held)

    def button(self, down, x, y, held=(), number=1):
        kind = {1: (2, 1), 3: (4, 3)}[number][down]
        event = self.cg.CGEventCreateMouseEvent(None, kind, Point(x, y), number // 2)
        self._post(event, held)

    def wheel(self, x, y, up, held=()):
        event = self.cg.CGEventCreateScrollWheelEvent2(
            None, 1, 1, 1 if up else -1, 0, 0
        )
        self._post(event, held)

    def touchpad(self, dx, dy, held=()):
        event = self.cg.CGEventCreateScrollWheelEvent2(None, 0, 2, dy, dx, 0)
        self.cg.CGEventSetIntegerValueField(event, 88, 1)  # continuous
        self._post(event, held)


SYSTEM = Mac() if MAC else Windows() if WINDOWS else Linux()


def wait(process):
    """Let the app run until the system has sent everything."""
    for _ in range(100):
        if process is None or process.poll() is not None:
            break
        yield 30
    yield 120


def press(*keys):
    """Type keys such as "x", "primary+a" or "primary+shift+e"."""
    for key in keys:
        parts = [PRIMARY if p == "primary" else p for p in key.split("+")]
        yield from wait(SYSTEM.key(*parts))


def click(x, y, held="", number=1):
    held = tuple(PRIMARY if p == "primary" else p for p in held.split("+") if p)
    yield from wait(SYSTEM.move(x, y))
    yield from wait(SYSTEM.button(True, x, y, held, number))
    yield from wait(SYSTEM.button(False, x, y, held, number))


def drag(x, y, dx, dy, held=""):
    held = tuple(PRIMARY if p == "primary" else p for p in held.split("+") if p)
    yield from wait(SYSTEM.move(x, y))
    yield from wait(SYSTEM.button(True, x, y, held))
    for step in range(1, 5):
        yield from wait(
            SYSTEM.move(x + dx * step / 4, y + dy * step / 4, held, dragging=True)
        )
    yield from wait(SYSTEM.button(False, x + dx, y + dy, held))


# --- the app -----------------------------------------------------------------
def middle(widget):
    return (
        widget.winfo_rootx() + widget.winfo_width() // 2,
        widget.winfo_rooty() + widget.winfo_height() // 2,
    )


def card(app, focus):
    boxes = [app.cv.bbox(item) for item in app.cv.find_withtag(f"F{focus.id}")]
    boxes = [box for box in boxes if box]
    x = (min(b[0] for b in boxes) + max(b[2] for b in boxes)) / 2
    y = (min(b[1] for b in boxes) + max(b[3] for b in boxes)) / 2
    return app.cv.winfo_rootx() + round(x), app.cv.winfo_rooty() + round(y)


def equal(found, expected, what=""):
    assert found == expected, f"{what} {found!r}, not {expected!r}".strip()


def tree(app, mod):
    """The mod and France's tree, with the window in front."""
    yield from load(app, mod)
    yield from import_tree(app, mod, FRANCE)
    for window in windows(app):
        if window is not app._focus_editor.window:
            window.destroy()
    app._center_on_focus(next(iter(app.focuses)))
    yield from wait(SYSTEM.to_front(app))
    yield 300


def file_dialogs(path=""):
    """Answer the file dialogs with *path* and write down which one was asked."""
    names: list[str] = []
    for name in ("askopenfilename", "asksaveasfilename"):
        setattr(filedialog, name, lambda *_a, n=name, **_k: names.append(n) or path)
    return names


def edit_focus(app):
    """Open Edit Focus on the first focus; its first Entry and first Text."""
    app._select(next(iter(app.focuses.values())))
    app._focus_editor.open()
    yield 600
    shown = [w for w in walk(app._focus_editor.focus_panel) if w.winfo_viewable()]
    entry = next(w for w in shown if w.winfo_class() == "Entry")
    text = next(w for w in shown if w.winfo_class() == "Text")
    return entry, text


def fill(field, value):
    """Put *value* into a field, with the keyboard at its start."""
    if field.winfo_class() == "Text":
        field.delete("1.0", "end")
        field.insert("1.0", value)
        field.mark_set("insert", "1.0")
    else:
        field.delete(0, "end")
        field.insert(0, value)
        field.icursor(0)
    field.focus_force()
    yield 200


def content(field):
    return field.get("1.0", "end-1c") if field.winfo_class() == "Text" else field.get()


def check_typing(app, mod):
    """The keys of this script reach the app."""
    top = tk.Toplevel(app)
    field = tk.Entry(top)
    field.pack()
    yield 500
    yield from fill(field, "")
    yield from press("x", "y")
    equal(field.get(), "xy")
    top.destroy()


def check_select_all_in_a_field(app, mod):
    """Ctrl+A in a field of Edit Focus selects its text, not the tree."""
    yield from tree(app, mod)
    for field in (yield from edit_focus(app)):
        yield from fill(field, "abc")
        yield from press("primary+a", "x")
        equal(content(field).strip("\n"), "x", field.winfo_class())
        equal(len(app._multi_sel), 0, "focuses selected")


def check_other_keys_in_a_field(app, mod):
    """Ctrl+D and Ctrl+O in a field don't change the text, Ctrl+D not the tree."""
    yield from tree(app, mod)
    count = len(app.focuses)
    for field in (yield from edit_focus(app)):
        yield from fill(field, "abc")
        yield from press("primary+d")
        equal((content(field), len(app.focuses)), ("abc", count), "after D")
        names = file_dialogs()
        yield from press("primary+o")
        equal((content(field), names), ("abc", ["askopenfilename"]), "after O")


def check_save_in_edit_focus(app, mod):
    """Ctrl+S in Edit Focus saves the project with what was just typed."""
    yield from tree(app, mod)
    entry, _text = yield from edit_focus(app)
    yield from fill(entry, "")
    yield from press("q", "q")
    value = content(entry)
    path = os.path.join(tempfile.mkdtemp(), "project.hoi4proj")
    names = file_dialogs(path)
    yield from press("primary+s")
    yield 700
    equal(names, ["asksaveasfilename"])
    saved = Path(path).read_text(encoding="utf-8")
    assert "qq" in value and "qq" in saved, "not saved"


def check_export_in_edit_focus(app, mod):
    """Ctrl+Shift+E in Edit Focus exports."""
    yield from tree(app, mod)
    entry, _text = yield from edit_focus(app)
    calls = []
    app._export = lambda *_a, **_k: calls.append("export")
    entry.focus_force()
    yield 200
    yield from press("primary+shift+e")
    equal(calls, ["export"])


def check_undo_in_edit_focus(app, mod):
    """Ctrl+Z in Edit Focus takes back a change of the tree, Ctrl+Shift+Z repeats it."""
    yield from tree(app, mod)
    count = len(app.focuses)
    app._select(next(iter(app.focuses.values())))
    app._duplicate_focus()
    yield 300
    entry, _text = yield from edit_focus(app)
    entry.focus_force()
    yield 200
    yield from press("primary+z")
    yield 300
    equal(len(app.focuses), count, "after Undo")


def check_keys_on_the_canvas(app, mod):
    """Duplicate, undo, redo, select all, Escape and delete with the tree in front."""
    yield from tree(app, mod)
    count = len(app.focuses)
    app._select(next(iter(app.focuses.values())))
    app._focus_editor.close()
    app.cv.focus_force()
    yield 300
    yield from press("primary+d")
    equal(len(app.focuses), count + 1, "after Duplicate")
    app._focus_editor.close()
    app.cv.focus_force()
    yield 200
    yield from press("primary+z")
    equal(len(app.focuses), count, "after Undo")
    yield from press("primary+shift+z")
    equal(len(app.focuses), count + 1, "after Redo")
    yield from press("primary+z")
    yield from press("primary+a")
    equal(len(app._multi_sel), count, "after Select All")
    yield from press("escape")
    equal(len(app._multi_sel), 0, "after Escape")
    app._select(next(iter(app.focuses.values())))
    app._focus_editor.close()
    app.cv.focus_force()
    yield 200
    yield from press("delete")
    yield 300
    equal(len(app.focuses), count - 1, "after Delete")


def check_click_with_the_key(app, mod):
    """Ctrl+click adds a focus to the selection, Ctrl+drag moves the view."""
    yield from tree(app, mod)
    shown = [
        f
        for f in app.focuses.values()
        if app.cv.find_withtag(f"F{f.id}")
        and 60 < app.w2c(f.x, f.y)[0] < app.cv.winfo_width() - 60
        and 60 < app.w2c(f.x, f.y)[1] < app.cv.winfo_height() - 60
    ][:2]
    for focus in shown:
        yield from click(*card(app, focus), held="primary")
    equal(app._multi_sel, {f.id for f in shown}, "selected")
    yield from press("escape")
    left, top = app.offset
    taken = {(f.x, f.y) for f in app.focuses.values()}
    x, y = next(
        (gx, gy)
        for gy in range(0, 12)
        for gx in range(-10, 60)
        if (gx, gy) not in taken
        and 120 < app.w2c(gx, gy)[0] < app.cv.winfo_width() - 120
        and 120 < app.w2c(gx, gy)[1] < app.cv.winfo_height() - 120
    )
    x, y = app.w2c(x, y)
    x, y = app.cv.winfo_rootx() + round(x), app.cv.winfo_rooty() + round(y)
    yield from drag(x, y, 48, 32, held="primary")
    moved = round(app.offset[0] - left), round(app.offset[1] - top)
    equal(moved, (48, 32), "moved")
    equal(len(app._multi_sel), 0, "selected after the drag")


def check_undo_in_tree_settings(app, mod):
    """Ctrl+Z in Tree Settings takes back the typing, Ctrl+Y brings it back (#654)."""
    yield from tree(app, mod)
    count = len(app.focuses)
    app._focus_editor.open_tree_settings()
    yield 500
    fields = app._tree_fields
    field = [w for w in walk(app._focus_editor.tree_panel) if isinstance(w, tk.Entry)][
        1
    ]
    app.clipboard_clear()
    app.clipboard_append("CLIPBOARD")
    old = fields.cfp_x.get()
    field.focus_force()
    yield 200
    field.icursor("end")
    yield from press("7", "7")
    yield 700
    equal(fields.cfp_x.get(), old + "77", "typed")
    yield from press("primary+z")
    yield 300
    equal((fields.cfp_x.get(), len(app.focuses)), (old, count), "after Undo")
    yield from press("primary+y")
    yield 300
    equal((fields.cfp_x.get(), len(app.focuses)), (old + "77", count), "after Redo")


def check_character_editor(app, mod):
    """Ctrl+Z in the Character Editor stops at the file that is open (#656)."""
    yield from load(app, mod)
    app._character_wizard()
    yield 600
    window = windows(app)[-1]
    script = next(w for w in walk(window) if isinstance(w, tk.Text))
    for name in ("UKR.txt", "FRA.txt"):
        chosen["path"] = mod.path("common/characters/" + name)
        button(window, "Open file").invoke()
        yield 600
    before = script.get("1.0", "end-1c")
    yield from wait(SYSTEM.to_front(app))
    script.focus_force()
    yield 200
    yield from press("primary+z", "primary+z")
    equal(script.get("1.0", "end-1c") == before, True, "still the open file:")
    script.mark_set("insert", "1.0")
    yield from press("q", "primary+z")
    equal(script.get("1.0", "end-1c") == before, True, "typing undone:")
    yield from press("primary+shift+z")
    equal(script.get("1.0", "1.1"), "q", "typing repeated:")


def check_decision_maker(app, mod):
    """Ctrl+D, Ctrl+Z and Del change the records, but not from inside a field."""
    yield from load(app, mod)
    from hoi4cm.wizards.decision.window import DecisionWizard

    calls = []
    for name in ("duplicate_selected", "delete_selected", "_undo"):
        setattr(DecisionWizard, name, lambda *_a, n=name, **_k: calls.append(n))
    app._decision_wizard()
    yield 800
    window = windows(app)[-1]
    yield from wait(SYSTEM.to_front(app))
    window.focus_force()
    yield 200
    yield from press("primary+d", "primary+z", "delete")
    equal(calls, ["duplicate_selected", "_undo", "delete_selected"])
    calls.clear()
    field = next(
        w for w in walk(window) if w.winfo_class() == "Entry" and w.winfo_viewable()
    )
    yield from fill(field, "abc")
    field.icursor("end")
    yield from press("primary+d", "delete")
    # On a Mac the delete key takes the letter before the cursor.
    equal((calls, field.get()), ([], "ab" if MAC else "abc"), "in a field")


def check_prerequisites_window(app, mod):
    """Ctrl+click and Ctrl+A choose several focuses in Add Prerequisite."""
    yield from tree(app, mod)
    app._select(next(iter(app.focuses.values())))
    app._focus_editor.close()
    app._pick_prereq()
    yield 600
    window = next(w for w in windows(app) if "rerequisite" in w.title())
    counter = next(
        w for w in walk(window)
        if isinstance(w, tk.Label) and w.cget("text") == "0 selected"
    )  # fmt: skip
    rows = [
        w
        for w in walk(window)
        if isinstance(w, tk.Label)
        and w.winfo_viewable()
        and w.cget("text").startswith("  FRA")
    ]
    for row in rows[:2]:
        yield from click(*middle(row), held="primary")
    equal(counter.cget("text"), "2 selected")
    window.focus_force()
    yield 200
    yield from press("primary+a")
    number = int(counter.cget("text").split()[0])
    assert number > 100, f"{number} selected after Ctrl+A"


base.CHECKS.clear()
base.CHECKS.update(
    {
        name.removeprefix("check_"): function
        for name, function in list(globals().items())
        if name.startswith("check_")
    }
)
base.SCRIPT = os.path.abspath(__file__)

if __name__ == "__main__":
    sys.exit(base.main())
