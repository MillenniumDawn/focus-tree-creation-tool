"""Temporary, never merged: what the shortcuts do on macOS, with real keys too."""

import os
import subprocess
import sys
import tempfile
import tkinter as tk

ROOT = os.path.abspath(os.environ.get("APP_ROOT", "."))
sys.path[:0] = [ROOT, os.path.join(ROOT, "src")]
os.environ["HOME"] = tempfile.mkdtemp()

import tkinter.messagebox as messagebox  # noqa: E402

for name in ("askyesno", "askokcancel", "showinfo", "showwarning", "showerror"):
    setattr(messagebox, name, lambda *_a, _n=name, **_k: calls.append(_n) or True)

from hoi4cm.app import App  # noqa: E402

calls: list[str] = []
COMMANDS = {
    "_new_tree_dialog", "_load", "_save", "_save_as", "_validate_tree", "_export",
    "_undo", "_redo", "_duplicate_focus", "_select_all_focuses", "_key_delete",
    "_toggle_grid", "_toggle_minimap", "_toggle_focus_list", "_fit_all",
    "_open_settings",
}  # fmt: skip
for name in COMMANDS:
    setattr(App, name, lambda _s, *_a, _n=name, **k: calls.append(_n + str(k or "")))

VIRTUAL = ("Undo", "Redo", "Cut", "Copy", "Paste", "SelectAll", "Clear")
KEYS = {
    "z": "command", "y": "command", "Z": "command shift", "s": "command",
    "S": "command shift", "o": "command", "n": "command", "a": "command",
    "e": "command", "E": "command shift", "d": "command", "v": "command",
    "c": "command", "x": "command", ",": "command", "f": "command",
}  # fmt: skip


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def synthetic(key, mods):
    name = {",": "comma"}.get(key, key)
    parts = [{"command": "Command", "shift": "Shift", "control": "Control"}[m]
             for m in mods.split()]
    return "<" + "-".join([*parts, "KeyPress", name]) + ">"


def real(key, mods):
    using = ", ".join(f"{m} down" for m in mods.split())
    script = (
        'tell application "System Events"\n'
        f"set frontmost of (first process whose unix id is {os.getpid()}) to true\n"
        f'keystroke "{key.lower()}" using {{{using}}}\n'
        "end tell"
    )
    return subprocess.Popen(
        ["osascript", "-e", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )


def main(app):
    yield 1500
    print("windowing system", app.tk.call("tk", "windowingsystem"),
          "Tk", app.tk.call("info", "patchlevel"),
          "screen", app.winfo_screenwidth(), app.winfo_screenheight(),
          "window", app.winfo_width(), app.winfo_height())
    app._focus_editor.open_tree_settings()
    yield 500
    entry = [w for w in walk(app._focus_editor.tree_panel) if isinstance(w, tk.Entry)][1]
    top = tk.Toplevel(app)
    text = tk.Text(top, undo=True, height=4)
    text.pack()
    yield 300
    seen = []
    app.bind_all(
        "<KeyPress>",
        lambda e: seen.append(f"key {e.keysym} state {e.state:#x} in {e.widget.winfo_class()}"),
        add="+",
    )
    for name in VIRTUAL:
        app.bind_all(f"<<{name}>>", lambda e, n=name: seen.append(f"<<{n}>>"), add="+")

    for title, widget in (("canvas", app.cv), ("entry", entry), ("text", text)):
        for key, mods in KEYS.items():
            for how in ("generated", "typed"):
                text.delete("1.0", "end")
                text.edit_reset()
                text.insert("1.0", "one")
                text.edit_separator()
                app._tree_fields.cfp_x.set("5")
                app.clipboard_clear()
                app.clipboard_append("7")
                widget.focus_force()
                yield 30
                calls.clear()
                seen.clear()
                if title == "entry" and not entry.winfo_viewable():
                    app._focus_editor.open_tree_settings()
                    app.update()
                widget.focus_force()
                app.update()
                seen.append(f"focus {app.focus_get().winfo_class()}")
                if how == "generated":
                    widget.event_generate(synthetic(key, mods))
                    yield 40
                else:
                    process = real(key, mods)
                    for _ in range(60):
                        yield 50
                        if process.poll() is not None:
                            break
                    yield 120
                    said = process.stdout.read().decode().strip()
                    if said:
                        seen.append(f"osascript: {said}")
                value = {"entry": app._tree_fields.cfp_x.get(),
                         "text": text.get("1.0", "end-1c")}.get(title, "")
                print(f"{title:7}{mods + ' ' + key:16}{how:10} calls={calls} "
                      f"seen={seen} value={value!r}", flush=True)
    top.destroy()

    frame = tk.Frame(app)
    frame.pack()
    radio = tk.Radiobutton(frame, text="A", value="a")
    check = tk.Checkbutton(frame, text="B")
    for widget in (radio, check):
        widget.pack()
    app.update()
    for widget in (frame, radio, check):
        print(widget.winfo_class(), "mapped", widget.winfo_ismapped(),
              "size", widget.winfo_width(), widget.winfo_height(),
              "tags", widget.bindtags())
    for widget in (radio, check):
        print(widget.winfo_class(), "indicatoron", widget.cget("indicatoron"))
    print("bound to", app.bind_class("Radiobutton"), app.bind_all())


app = App()
steps = main(app)


def advance():
    try:
        app.after(next(steps), advance)
    except StopIteration:
        app.after(50, app.destroy)
    except BaseException:
        import traceback

        traceback.print_exc()
        app.after(50, app.destroy)


app.after(100, advance)
app.mainloop()
