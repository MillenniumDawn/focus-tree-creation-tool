"""Temporary: run the fixes of the open pull requests in the real app on a mod.

    python .github/all_platforms.py MOD_FOLDER ORIGINAL_FOLDER [name ...]

Each check runs in its own process, on a fresh copy of the files it can write.
ORIGINAL_FOLDER holds the same files and is only read. Prints one line per check
and ends with exit code 1 if one fails.
"""

from __future__ import annotations

import filecmp
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import traceback
from pathlib import Path

ROOT = Path(os.environ.get("APP_ROOT") or Path(__file__).resolve().parents[1])
SHOTS = os.environ.get("SHOTS", "")
SCRIPT = __file__
PRIMARY = "Command" if sys.platform == "darwin" else "Control"
FOCUS = "common/national_focus/"
FRANCE, UKRAINE = FOCUS + "05_france.txt", FOCUS + "05_ukraine.txt"
SHARED, SHARED2 = FOCUS + "02_EU_POTEF_shared.txt", FOCUS + "01_EU_USoE_shared.txt"
WRITTEN = (
    "common/national_focus",
    "common/characters",
    "common/decisions",
    "common/dynamic_modifiers",
    "common/ideas",
    "common/scripted_effects",
    "common/scripted_localisation",
    "events",
    "localisation/english",
    "interface",
)

LABELS = {"id": "Idea ID:", "key": "Name loc key:", "name": "Display name:"}
asked: list[tuple[str, str]] = []
answers = {"askyesno": True, "askokcancel": True, "askyesnocancel": False}
chosen = {"path": ""}


class Mod:
    """The mod folder and an untouched copy of the files that a check can write."""

    def __init__(self, root: str, original: str) -> None:
        self.root, self.original = Path(root), Path(original)

    def path(self, rel: str) -> str:
        return str(self.root / rel)

    def _changed(self) -> list[str]:
        out = []
        for folder in WRITTEN:
            names = set()
            for base in (self.root, self.original):
                for path in (base / folder).rglob("*"):
                    if path.is_file():
                        names.add(path.relative_to(base).as_posix())
            for name in sorted(names):
                ours, theirs = self.root / name, self.original / name
                if not (ours.exists() and theirs.exists()):
                    out.append(name)
                elif not filecmp.cmp(ours, theirs, shallow=True):
                    out.append(name)
        return out

    def changes(self) -> dict[str, tuple[int, int]]:
        """Lines added and removed per file, line ends included."""
        found = {}
        for name in self._changed():
            ours, theirs = self.root / name, self.original / name
            if not theirs.exists():
                found[name] = (len(ours.read_bytes().splitlines()), 0)
                continue
            text = subprocess.run(
                ["git", "-c", "core.autocrlf=false", "diff", "--no-index"]
                + ["--numstat", str(theirs), str(ours)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            ).stdout
            if text.strip():
                added, removed, *_ = text.split()
                found[name] = (int(added), int(removed))
        return found

    def reset(self) -> None:
        for name in self._changed():
            ours, theirs = self.root / name, self.original / name
            if theirs.exists():
                shutil.copy2(theirs, ours)
            else:
                ours.unlink()


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def windows(app):
    return [w for w in walk(app) if isinstance(w, tk.Toplevel) and w.winfo_viewable()]


def button(widget, text):
    found = [
        w
        for w in walk(widget)
        if isinstance(w, tk.Button) and w.cget("text").strip().startswith(text)
    ]
    assert found, f"no button {text!r}"
    return found[0]


def press(app, widget, *keys):
    """Send real key events to *widget*, which has to get the keyboard first."""
    for key in keys:
        widget.focus_force()
        app.update()
        widget.event_generate(key)
        app.update()


def click(app, widget, x, y, times=1):
    for number in range(times):
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            widget.event_generate(event, x=x, y=y, time=1000 + 60 * number)
    app.update()


def load(app, mod):
    chosen["path"] = str(mod.root)
    app._load_mod()
    yield 1500
    for window in windows(app):
        window.destroy()
    yield 200


def import_tree(app, mod, rel):
    app._import_txt(path=mod.path(rel))
    yield 900


def load_shared(app, mod, rel):
    chosen["path"] = mod.path(rel)
    app._load_extra_tree("shared")
    yield 1200


def set_cost(app, focus, value):
    app._select(focus)
    app._fv_cost.set(value)
    app._apply()


def owned(app, tree_idx):
    return [f for f in app.focuses.values() if f.tree_idx == tree_idx]


def tree_files(app):
    trees = [app.workspace.main_tree, *app.workspace.extra_trees]
    return [os.path.basename(tree.export_path) for tree in trees]


# --- the checks ---------------------------------------------------------------


def check_roundtrip(app, mod):
    """Import and export a tree: no change without an edit, one line with one."""
    yield from load(app, mod)
    names = [FRANCE, UKRAINE, FOCUS + "05_russia.txt"]
    for rel in names:
        if not os.path.exists(mod.path(rel)):
            print("   no", rel)
            continue
        yield from import_tree(app, mod, rel)
        app._export(to_mod=True)
        yield 1200
        assert mod.changes() == {}, (rel, mod.changes())
        focus = list(app.focuses.values())[20]
        set_cost(app, focus, "3" if focus.cost != 3 else "4")
        app._export(to_mod=True)
        yield 1200
        assert mod.changes() == {rel: (1, 1)}, (rel, mod.changes())
        mod.reset()


def check_652(app, mod):
    """Save a project with an edit in the main tree and one in a shared tree."""
    project = os.path.join(tempfile.mkdtemp(), "france.json")
    yield from load(app, mod)
    yield from import_tree(app, mod, FRANCE)
    yield from load_shared(app, mod, SHARED)
    set_cost(app, owned(app, 0)[20], "3")
    set_cost(app, owned(app, 1)[3], "4")
    chosen["path"] = project
    app._save_as()
    yield 700
    return project


def check_652b(app, mod):
    """That project, opened before its mod, exports to its own files."""
    project = os.environ["PROJECT"]
    chosen["path"] = project
    app._load()
    yield 900
    yield from load(app, mod)
    names = [os.path.basename(FRANCE), os.path.basename(SHARED)]
    assert tree_files(app) == names, tree_files(app)
    app._export(to_mod=True)
    yield 1500
    changes = mod.changes()
    assert changes.get(FRANCE) == (1, 1), changes
    assert not [n for n in changes if "05_FRA" in n or n == SHARED], changes


def check_653(app, mod):
    """A duplicate stays in the shared tree of its original."""
    yield from load(app, mod)
    yield from import_tree(app, mod, UKRAINE)
    yield from load_shared(app, mod, SHARED)
    yield from load_shared(app, mod, SHARED2)
    before = len(owned(app, 1))
    app._select(next(f for f in app.focuses.values() if f.name == "POTEF102"))
    app._duplicate_focus()
    yield 700
    (copy,) = [f for f in app.focuses.values() if "_copy" in f.name]
    assert copy.tree_idx == 1 and len(owned(app, 1)) == before + 1
    rows = [i.summary for i in app._loaded_trees_inner._items]
    assert str(before + 1) in rows[0], rows
    app._export_extra_tree(1)
    yield 1500
    changes = mod.changes()
    assert changes.get(SHARED, (0, 1))[0] > 5 and SHARED2 not in changes, changes
    text = Path(mod.path(SHARED)).read_text(encoding="utf-8-sig")
    assert copy.name in text
    mod.reset()
    app._unload_extra_tree(1)
    yield 700
    app._export_extra_tree(1)
    yield 1500
    assert mod.changes() == {}, mod.changes()


def check_654(app, mod):
    """Undo takes back what is typed in Tree Settings, not the import."""
    yield from load(app, mod)
    yield from import_tree(app, mod, FRANCE)
    count = len(app.focuses)
    app._focus_editor.open_tree_settings()
    yield 500
    entries = [w for w in walk(app._focus_editor.tree_panel) if isinstance(w, tk.Entry)]
    field, fields = entries[1], app._tree_fields
    old = fields.cfp_x.get()
    app.clipboard_clear()
    app.clipboard_append("CLIPBOARD")
    press(app, field, "<End>", *"777")
    yield 800
    assert fields.cfp_x.get() == old + "777", fields.cfp_x.get()
    press(app, field, f"<{PRIMARY}-z>")
    yield 400
    assert (fields.cfp_x.get(), len(app.focuses)) == (old, count)
    press(app, field, f"<{PRIMARY}-y>")
    yield 400
    assert (fields.cfp_x.get(), len(app.focuses)) == (old + "777", count)
    app._undo()
    yield 400
    assert (fields.cfp_x.get(), len(app.focuses)) == (old, count)
    app._export(to_mod=True)
    yield 1200
    assert mod.changes() == {}, mod.changes()


def check_655(app, mod):
    """One click in Set Edit Targets chooses nothing, and an export asks."""
    yield from load(app, mod)
    yield from import_tree(app, mod, UKRAINE)
    set_cost(app, list(app.focuses.values())[3], "9")

    def targets():
        app._show_post_load_prompt()
        app.update()
        window = next(w for w in windows(app) if w.title() == "Set Edit Targets")
        files = next(
            w
            for w in walk(window)
            if isinstance(w, tk.Listbox)
            and any("05_france" in w.get(i) for i in range(w.size()))
        )
        row = next(i for i in range(files.size()) if "05_france" in files.get(i))
        files.see(row)
        app.update()
        x, y, _w, _h = files.bbox(row)
        return window, files, x + 20, y + 6

    for times, file, expected in (
        (1, "05_ukraine.txt", {UKRAINE: (1, 1)}),
        (2, "05_france.txt", {}),
    ):
        window, files, x, y = targets()
        yield 500
        click(app, files, x, y, times)
        yield 300
        if SHOTS:
            shot(f"655_{times}_clicks")
        button(window, "Confirm").invoke()
        yield 500
        asked.clear()
        answers["askyesno"] = False
        app._export(to_mod=True)
        yield 1500
        assert tree_files(app)[0] == file, tree_files(app)
        assert mod.changes() == expected, (times, mod.changes(), asked)
        assert bool([a for a in asked if a[0] == "askyesno"]) == (times == 2), asked
        mod.reset()
    answers["askyesno"] = True


def check_656(app, mod):
    """Undo in the Character Editor stops at the file that is open."""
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
    press(app, script, *[f"<{PRIMARY}-z>"] * 3)
    yield 300
    assert script.get("1.0", "end-1c") == before
    button(window, "Save").invoke()
    yield 900
    assert mod.changes() == {}, mod.changes()


def check_657(app, mod):
    """A spirit shows and saves the name that the game reads, and so does a copy."""
    yield from load(app, mod)
    app._national_spirit_wizard()
    yield 700
    window = windows(app)[-1]

    def field(label):
        for row in walk(window):
            parts = row.winfo_children() if isinstance(row, tk.Frame) else []
            if len(parts) > 1 and isinstance(parts[1], tk.Entry):
                if isinstance(parts[0], tk.Label) and parts[0]["text"] == label:
                    return parts[1]
        raise AssertionError(f"no field {label}")

    def enter(**values):
        for label, value in values.items():
            entry = field(LABELS[label])
            entry.focus_force()
            entry.delete(0, "end")
            entry.insert(0, value)
        app.update()

    def shown():
        return tuple(field(LABELS[label]).get() for label in ("id", "key", "name"))

    # A new spirit.
    enter(id="UKR_test_new", name="First name")
    yield 300
    button(window, "Save").invoke()
    yield 1200
    new = "common/ideas/UKR_test_new.txt"
    with open(mod.path(new), encoding="utf-8") as file:
        script = file.read()
    assert "TAG" not in script and "tag = UKR" in script, script
    assert "picture = UKR_test_new" in script and "name =" not in script, script
    texts = "localisation/english/UKR_test_new_l_english.yml"
    with open(mod.path(texts), encoding="utf-8-sig") as file:
        assert ' UKR_test_new: "First name"' in file.read()
    assert sorted(mod.changes()) == [new, texts], mod.changes()

    # One of the mod that has the name of another one.
    button(window, "Browse Existing").invoke()
    yield 1200
    dialog = windows(app)[-1]
    rows = next(w for w in walk(dialog) if isinstance(w, tk.Listbox))
    spirit, key = "UKR_idea_pro_ukraine_reform_2", "UKR_idea_pro_ukraine_reform_1"
    place = next(n for n, row in enumerate(rows.get(0, "end")) if spirit in row)
    rows.selection_clear(0, "end")
    rows.selection_set(place)
    button(dialog, "Load Selected").invoke()
    yield 900
    assert shown() == (spirit, key, "Reformed Government."), shown()
    mod.reset()
    asked.clear()
    button(window, "Save").invoke()
    yield 900
    assert mod.changes() == {}, mod.changes()
    assert not [a for a in asked if a[0] == "askyesno"], asked

    enter(name="A better government.")
    for answer in (False, True):
        answers["askyesno"] = answer
        asked.clear()
        button(window, "Save").invoke()
        yield 1200
        [question] = [text for kind, text in asked if kind == "askyesno"]
        assert key in question and spirit not in question.split(), question
        found = mod.changes()
        assert [*found.values()] == [(1, 1)] * answer, found
    print("   spirits in the question:", question.count("UKR_"), "changes:", found)

    # A copy with a name of its own.
    mod.reset()
    asked.clear()
    enter(id="UKR_test_copy", key="UKR_test_copy", name="A copy")
    yield 300
    button(window, "Save").invoke()
    yield 1200
    # It is added to the file that the original is in.
    [file_name] = [n for n in mod.changes() if n.startswith("common/ideas")]
    with open(mod.path(file_name), encoding="utf-8-sig") as file:
        copy = file.read().split("UKR_test_copy = {")[1]
    assert copy.split("}")[0].count("name = UKR_test_copy\n") == 1, copy[:300]
    assert mod.changes()[file_name][1] == 0, mod.changes()
    names = [n for n in mod.changes() if n.endswith("UKR_test_copy_l_english.yml")]
    with open(mod.path(names[0]), encoding="utf-8-sig") as file:
        assert ' UKR_test_copy: "A copy"' in file.read()
    assert not [a for a in asked if a[0] == "askyesno"], asked


def named_field(window, label):
    """The field of the Decision Maker's form with this label."""
    row = next(
        w
        for w in walk(window)
        if isinstance(w, tk.Label) and w["text"].lower() == label.lower()
    ).master
    while True:
        for widget in walk(row):
            if isinstance(widget, (tk.Entry, tk.Text, tk.Checkbutton)):
                return widget
        row = row.master


def pick_decision(app, window, name, title):
    """Search for a decision in the list by its ID, and click its title."""
    search = next(
        w for w in walk(window) if isinstance(w, tk.Entry) and w.winfo_ismapped()
    )
    search.delete(0, "end")
    search.insert(0, name)
    yield 700
    found = [w for w in walk(window) if isinstance(w, tk.Label)]
    label = next(w for w in found if w["text"].startswith(title))
    label.event_generate("<Button-1>")
    yield 300


def check_658(app, mod):
    """Undo in the Decision Maker goes one edit back and shows it. Redo returns."""
    yield from load(app, mod)
    app._decision_wizard()
    yield 700
    window = windows(app)[-1]
    ukraine = "common/decisions/Ukraine.txt"
    chosen["path"] = mod.path(ukraine)
    button(window, "Import .txt").invoke()
    yield 2500
    cost, once, effect = (
        "Cost (Political Power)",
        "fire_only_once — disappears after first use",
        "complete_effect  (fires immediately on selection)",
    )

    def shown():
        """The open decision, and what its fields have."""
        record = named_field(window, "Decision ID").get()
        lines = named_field(window, effect).get("1.0", "end-1c").count("\n")
        badge = [
            w for w in walk(window) if isinstance(w, tk.Label) and w["text"] == "ONCE"
        ]
        return record, named_field(window, cost).get(), bool(badge), lines

    def timed(action):
        start = time.perf_counter()
        action()
        app.update()
        return round(1000 * (time.perf_counter() - start))

    def go(name, field=None):
        took.append(timed(button(window, name).invoke))
        if field:
            assert window.focus_lastfor() is named_field(window, field), name
        return shown()

    took = []
    yield from pick_decision(app, window, "UKR_subsidies", "Request Subs")
    start = shown()
    assert start[:3] == ("UKR_subsidies", "50", False), start
    entry = named_field(window, cost)
    entry.icursor("end")
    keys = [timed(lambda: press(app, entry, "<Key-5>")) for _ in range(3)]
    named_field(window, once).invoke()
    yield 300
    yield from pick_decision(app, window, "UKR_buildings", "Request Fact")
    box = named_field(window, effect)
    box.insert("end", "\nadd_stability = 0.1")
    yield 300
    lines = shown()[3]
    button(window, "+ New Decision").invoke()
    yield 500
    if SHOTS:
        shot("658_edited")
    button(window, "Save").invoke()
    yield 1500
    saved = mod.changes()
    texts = "localisation/english/UKR_decisions_l_english.yml"
    assert saved == {ukraine: (14, 1), texts: (2, 0)}, saved

    subsidies, buildings = ("UKR_subsidies",), ("UKR_buildings", "50", False)
    assert go("Undo") == (*buildings, lines), shown()
    assert go("Undo", effect) == (*buildings, lines - 1), shown()
    assert go("Undo", once) == (*subsidies, "50555", False, start[3]), shown()
    assert go("Undo", cost) == start, shown()
    if SHOTS:
        shot("658_undone")
    press(app, named_field(window, cost), "<<Undo>>")
    assert shown() == start, "the import is gone"
    button(window, "Save").invoke()
    yield 1500
    # A save leaves the texts of a decision that is gone, as after Delete.
    assert mod.changes() == {texts: (2, 0)}, mod.changes()

    assert go("Redo", cost) == (*subsidies, "50555", False, start[3]), shown()
    assert go("Redo", once) == (*subsidies, "50555", True, start[3]), shown()
    assert go("Redo", effect) == (*buildings, lines), shown()
    go("Redo")
    button(window, "Save").invoke()
    yield 1500
    assert mod.changes() == saved, (saved, mod.changes())
    print("   ms for a key:", keys, "and for Undo and Redo:", took, "saved:", saved)
    window.destroy()


def scroll_to(widget):
    """Scroll a form until this widget is at the top."""
    canvas = widget
    while not isinstance(canvas, tk.Canvas):
        body, canvas = canvas, canvas.master
    top = widget.winfo_rooty() - body.winfo_rooty() - 40
    canvas.yview_moveto(max(top, 0) / body.winfo_height())
    canvas.update()


def save(window):
    """Press Save, and return what the window answers."""
    asked.clear()
    button(window, "Save").invoke()
    yield 1500
    return asked[-1] if asked else ("", "")


def put(entry, value):
    entry.focus_force()
    entry.delete(0, "end")
    entry.insert(0, value)
    entry.update()


def check_659(app, mod):
    """The Decision Maker saves no decision or category that the mod has already."""
    yield from load(app, mod)
    app._decision_wizard()
    yield 700
    window = windows(app)[-1]
    ukraine = "common/decisions/Ukraine.txt"
    chosen["path"] = mod.path(ukraine)
    read = button(window, "Import .txt")
    read.invoke()
    yield 2500

    # The same file once more: No leaves the list alone, Yes stops the save.
    for answer in (False, True):
        answers["askyesno"] = answer
        asked.clear()
        read.invoke()
        yield 3000
        [question] = [text for kind, text in asked if kind == "askyesno"]
        assert "(828)" in question and len(question) < 700, question
        kind, text = yield from save(window)
        assert mod.changes() == {}, mod.changes()
        assert (kind == "showerror") == answer, (kind, text)
    assert "and 818 more" in text and "Ukraine.txt" in text, text
    if SHOTS:
        shot("659_twice")
    button(window, "Undo").invoke()
    yield 500
    kind, text = yield from save(window)
    assert kind != "showerror" and mod.changes() == {}, (text, mod.changes())

    # A renamed decision takes the ID of the next one.
    old, taken = "UKR_territorial_defense_17", "UKR_territorial_defense_18"
    yield from pick_decision(app, window, old, "Create")
    entry = named_field(window, "Decision ID")
    assert entry.get() == old, entry.get()
    put(entry, taken)
    kind, text = yield from save(window)
    assert kind == "showerror" and f"Ukraine.txt: {taken}" in text, text
    assert mod.changes() == {}, mod.changes()
    put(entry, "UKR_territorial_defense_99")
    kind, text = yield from save(window)
    assert kind != "showerror", text
    assert mod.changes()[ukraine] == (1, 1), mod.changes()
    window.destroy()
    mod.reset()


def check_659b(app, mod):
    """Nor does it save a new one, and the category is left out."""
    yield from load(app, mod)
    app._decision_wizard()
    yield 700
    window = windows(app)[-1]
    button(window, "+ New Category").invoke()
    yield 300
    put(named_field(window, "Category ID"), "UKR_fedrada_category")
    button(window, "+ New Decision").invoke()
    yield 300
    put(named_field(window, "Decision ID"), "UKR_get_50_buggies")
    kind, text = yield from save(window)
    assert kind == "showerror" and "Ukraine.txt: UKR_get_50_buggies" in text, text
    assert mod.changes() == {}, mod.changes()
    put(named_field(window, "Decision ID"), "UKR_test_new_decision")
    kind, text = yield from save(window)
    place = "99_UKR_decision_categories.txt: UKR_fedrada_category"
    assert kind != "showerror" and place in text, (kind, text)
    scripts = [name for name in mod.changes() if name.startswith("common")]
    assert len(scripts) == 1 and "/categories/" not in scripts[0], mod.changes()
    with open(mod.path(scripts[0]), encoding="utf-8") as file:
        script = file.read()
    assert "UKR_fedrada_category = {" in script, script
    assert "UKR_test_new_decision = {" in script, script


def _check_taken(app, mod, command, label, taken, place):
    """A new record with an ID that the mod has is refused, one with another is not."""
    yield from load(app, mod)
    getattr(app, command)()
    yield 700
    window = windows(app)[-1]
    put(named_field(window, label), taken)
    yield 300
    kind, text = yield from save(window)
    assert kind == "showerror" and place in text and taken in text, (kind, text)
    assert mod.changes() == {}, mod.changes()
    print("  ", text.replace("\n", " ")[:300])
    put(named_field(window, label), taken + "9")
    yield 300
    kind, text = yield from save(window)
    assert kind != "showerror" and mod.changes(), (kind, text)
    print("  ", mod.changes())


def check_659_spirit(app, mod):
    """The National Spirit Builder doesn't define a spirit a second time."""
    taken = "UKR_kmdb_materiel_manufacturer"
    place = "01_defense_companies_ideas.txt"
    yield from _check_taken(
        app, mod, "_national_spirit_wizard", "Idea ID:", taken, place
    )


def check_659_modifier(app, mod):
    """Dynamic Modifier doesn't define a modifier a second time."""
    taken, place = "UKR_liberals_modifier", "99_UKR_dynamic_modifiers.txt"
    label = "MODIFIER ID  (must match add_dynamic_modifier = { modifier = ... })"
    yield from _check_taken(app, mod, "_dyn_mod_wizard", label, taken, place)


def check_659_event(app, mod):
    """The Event Maker doesn't define an event a second time."""
    label = "Event ID  (namespace.number)"
    yield from _check_taken(
        app, mod, "_event_wizard", label, "ukraine_maidan.1", "Ukraine.txt"
    )


def check_660(app, mod):
    """The Decision Maker shows icons with conditions, and only replaces them if asked."""
    yield from load(app, mod)
    app._decision_wizard()
    yield 700
    window = windows(app)[-1]
    cartels = "common/decisions/Cartel Decisions.txt"
    chosen["path"] = mod.path(cartels)
    button(window, "Import .txt").invoke()
    yield 2500
    name = "MEX_yucatan_tamaulipas_cartel"
    yield from pick_decision(app, window, name, "Reduce Tamau")
    assert named_field(window, "Decision ID").get() == name
    box = named_field(window, "Icon  (with conditions)")
    icons = box.get("1.0", "end-1c")
    assert icons.count("icon = {") == icons.count("trigger = {") == 4, icons
    kind, text = yield from save(window)
    assert kind != "showerror" and mod.changes() == {}, (text, mod.changes())
    if SHOTS:
        scroll_to(box)
        shot("660_conditions")

    place = box.search("GFX_decision_tamaulpas_medium", "1.0")
    box.insert(place + " lineend", "_new")
    kind, text = yield from save(window)
    assert mod.changes() == {cartels: (1, 1)}, (text, mod.changes())

    button(window, "Use one image instead").invoke()
    yield 500
    icon = named_field(window, "Icon")
    assert icon.get() == "GFX_decision_tamaulpas_high", icon.get()
    put(icon, "GFX_decision_generic_army_support")
    if SHOTS:
        scroll_to(icon)
        shot("660_one")
    kind, text = yield from save(window)
    assert mod.changes() == {cartels: (1, 27)}, (text, mod.changes())

    for _step in range(3):
        button(window, "Undo").invoke()
        yield 300
        if "Icon  (with conditions)".lower() in {
            w["text"].lower() for w in walk(window) if isinstance(w, tk.Label)
        }:
            break
    kind, text = yield from save(window)
    assert mod.changes() in ({cartels: (1, 1)}, {}), (text, mod.changes())


def script_and_texts(mod):
    """Each file of the mod that can name a focus, by its path."""
    for folder in ("common", "events", "history", "localisation"):
        for path in sorted((mod.root / folder).rglob("*")):
            if path.suffix in (".txt", ".yml"):
                yield path.relative_to(mod.root).as_posix(), path


def check_661(app, mod):
    """Bulk Rename changes the IDs in the script of the tree, then in all other files."""
    yield from load(app, mod)
    yield from import_tree(app, mod, UKRAINE)
    ids = {focus.name for focus in app.focuses.values()}
    named = re.compile(rb"\bUKR_\w+")
    before = {}
    for rel, path in script_and_texts(mod):
        data = path.read_bytes()
        assert b"UKN_" not in data, rel
        if ids.intersection(x.decode() for x in named.findall(data)):
            before[rel] = data
    print(f"   files that name one of the {len(ids)} focuses: {len(before)}")
    try:
        yield from _check_661(app, mod, ids, before)
    finally:
        for rel, data in before.items():
            Path(mod.path(rel)).write_bytes(data)


def _check_661(app, mod, ids, before):
    app._bulk_rename_dialog()
    yield 400
    window = windows(app)[-1]
    fields = [w for w in walk(window) if isinstance(w, tk.Entry)]
    for field, prefix in zip(fields, ("UKR_", "UKN_"), strict=True):
        put(field, prefix)
    button(window, f"Rename {len(ids)} IDs").invoke()
    yield 800
    assert all(focus.name.startswith("UKN_") for focus in app.focuses.values())
    window = windows(app)[-1]
    texts = [w["text"] for w in walk(window) if isinstance(w, tk.Label)]
    print("   " + next(text for text in texts if "old ID" in text))
    if SHOTS:
        shot("661_list")
    button(window, "Rename").invoke()
    yield 800
    assert not window.winfo_exists()
    app._export(to_mod=True)
    yield 1500

    left, script = set(), ""
    for rel, old in before.items():
        text = Path(mod.path(rel)).read_bytes().decode("utf-8-sig")
        back = text.replace("UKN_", "UKR_").splitlines()
        lines = old.decode("utf-8-sig").splitlines()
        if rel.endswith(".yml"):  # A text that something else uses, too, is copied.
            back = [x for i, x in enumerate(back) if not i or x != back[i - 1]]
            lines = [x for i, x in enumerate(lines) if not i or x != lines[i - 1]]
        else:
            script += text
            left |= ids.intersection(re.findall(r"(?<![.:@$-])\bUKR_\w+", text))
        for number, (new, was) in enumerate(zip(back, lines, strict=False)):
            assert new == was, (rel, number, lines[number - 3 : number + 5], new)
        assert back == lines, rel
    print(f"   also the ID of something else: {sorted(left)}")
    assert 5 < len(left) < 20
    keys = r"(?:has_completed_focus|complete_national_focus|focus|unlock_national_focus)"
    found = re.findall(rf"\b{keys} = \"?(UKR_\w+)", script)
    assert not ids.intersection(found), found
    assert not ids.intersection(re.findall(r"Focus (UKR_\w+)", script))
    assert "has_completed_focus = UKN_ukraine_elections" in script

    app._undo()
    yield 300
    names = {focus.name for focus in app.focuses.values()}
    assert names == ids, names ^ ids


def check_661b(app, mod):
    """A new ID in the form is in the script of the tree, and the window offers more."""
    yield from load(app, mod)
    yield from import_tree(app, mod, UKRAINE)
    focus = named_focus(app, "UKR_ukraine_elections")
    others = [f.name for f in app.focuses.values() if focus.name in str(vars(f))]
    app._select(focus)
    app._focus_editor.open()
    app._fv_name.set("UKR_new_elections")
    yield 800
    if SHOTS:
        shot("661_form")
    text = " ".join(w["text"] for w in shown_labels(app._focus_editor.window))
    assert "Other files of the mod can still have the ID UKR_ukraine_elections" in text
    assert app._focus_editor.close()
    yield 300
    left = [f.name for f in app.focuses.values() if "UKR_ukraine_elections" in str(vars(f))]
    print(f"   focuses that named it: {len(others)}, that still do: {len(left)}")
    assert len(others) > 3 and not left
    app._select(named_focus(app, "UKR_lyvochkin"))
    app._duplicate_focus()
    yield 300
    code = app._build_focus_code(app.selected)
    assert 'Focus UKR_lyvochkin_copy"' in code, code
    app._undo()
    app._undo()
    yield 300
    assert [f.name for f in app.focuses.values() if "UKR_new_elections" in str(vars(f))] == []
    app._export(to_mod=True)
    yield 1200
    assert mod.changes() == {}, mod.changes()


def named_focus(app, name):
    return next(f for f in app.focuses.values() if f.name == name)


def shown_labels(window):
    return [w for w in walk(window) if isinstance(w, tk.Label) and w.winfo_viewable()]


def check_699(app, mod):
    """A new icon of a modifier goes to the file with the mod's idea icons."""
    yield from load(app, mod)
    app._dyn_mod_wizard()
    yield 700
    window = windows(app)[-1]
    entries = [w for w in walk(window) if isinstance(w, tk.Entry)]
    values = ("UKR_test_one", "GFX_idea_ukr_my_new_icon")
    for entry, value in zip(entries, values, strict=False):
        entry.delete(0, "end")
        entry.insert(0, value)
    yield 300
    for _ in range(2):  # The second one changes nothing.
        button(window, "Save").invoke()
        yield 1200
        changes = {n: c for n, c in mod.changes().items() if n.startswith("interface")}
        assert changes == {"interface/MD_ideas.gfx": (4, 0)}, changes


def check_700(app, mod):
    """Search filters change one line, whatever is between them."""
    yield from load(app, mod)
    russia = FOCUS + "05_russia.txt"
    yield from import_tree(app, mod, russia)
    one = "search_filters = { FOCUS_FILTER_POLITICAL }"
    with open(mod.path(russia), encoding="utf-8-sig") as file:
        name = re.findall(r"\tid = (\S+)", file.read().split(one)[0])[-1]
    focus = next(f for f in app.focuses.values() if f.name == name)
    for typed in (
        "FOCUS_FILTER_POLITICAL  FOCUS_FILTER_STABILITY",
        "FOCUS_FILTER_POLITICAL,\tFOCUS_FILTER_STABILITY",
        '"FOCUS_FILTER_POLITICAL" "FOCUS_FILTER_STABILITY"',
        "{ FOCUS_FILTER_POLITICAL FOCUS_FILTER_STABILITY }",
        "search_filters = { FOCUS_FILTER_POLITICAL FOCUS_FILTER_STABILITY }",
    ):
        app._select(focus)
        app._fv_search.set(typed)
        app._apply()
        app._export(to_mod=True)
        yield 1200
        found = mod.changes()
        print(f"   {typed!r}: {found}")
        assert found == {russia: (1, 1)}, (typed, found)
        line = "search_filters = { FOCUS_FILTER_POLITICAL FOCUS_FILTER_STABILITY }"
        with open(mod.path(russia), encoding="utf-8-sig") as file:
            assert line in file.read().split(f"id = {name}\n")[1][:900]


def check_703(app, mod):
    """Focus Code joins two lines of filters and names a field that is there twice."""
    yield from load(app, mod)
    yield from import_tree(app, mod, UKRAINE)
    focus = next(
        f
        for f in app.focuses.values()
        if f.name == "UKR_invest_in_ministry_of_infrastructure"
    )
    app._select(focus)
    before = dict(vars(focus))

    def apply(added):
        app._view_code()
        app.update()
        window = next(w for w in windows(app) if "Focus Code" in w.title())
        button(window, "Edit Code").invoke()
        app.update()
        text = next(w for w in walk(window) if isinstance(w, tk.Text))
        end = text.search("}", "end", backwards=True)
        text.insert(end, f"\t\t{added}\n")
        asked.clear()
        button(window, "Apply Changes").invoke()
        app.update()
        return window

    window = apply("cost = 3")
    yield 400
    print("  ", asked, app.error_text() if hasattr(app, "error_text") else "")
    assert vars(focus) == before, "the focus changed"
    window.destroy()
    yield 200
    window = apply("search_filters = { FOCUS_FILTER_POLITICAL }")
    yield 400
    assert focus.search_filters == "FOCUS_FILTER_INDUSTRY FOCUS_FILTER_POLITICAL"
    window.destroy()
    app._export(to_mod=True)
    yield 1200
    assert mod.changes() == {UKRAINE: (1, 1)}, mod.changes()


def check_695(app, mod):
    """An import names an unmatched brace, and no export writes to that file."""
    path = mod.path(UKRAINE)
    with open(path, encoding="utf-8", newline="") as file:
        text = file.read()
    place = text.index("id = UKR_form_an_alliance_of_right_wing_youth")
    line = "set_temp_variable = { temp_opinion = 3 }"
    place = text.index(line, place)
    broken = text[: place + len(line) - 1] + text[place + len(line) :]

    def write(script):
        with open(path, "w", encoding="utf-8", newline="") as file:
            file.write(script)

    def is_untouched():
        with open(path, encoding="utf-8", newline="") as file:
            return file.read() == broken

    yield from load(app, mod)
    write(broken)
    asked.clear()
    yield from import_tree(app, mod, UKRAINE)
    print("  ", asked)
    named = "05_ukraine.txt: set_temp_variable = { temp_opinion = 3\n"
    assert any(named in message for _kind, message in asked), asked
    assert len(owned(app, 0)) == 579, len(owned(app, 0))
    app._export(to_mod=True)
    yield 1200
    assert is_untouched(), "an export without an edit changed the file"

    focus = next(
        f for f in owned(app, 0) if f.name == "UKR_invest_in_ministry_of_infrastructure"
    )
    set_cost(app, focus, "12.5")
    asked.clear()
    app._export(to_mod=True)
    yield 1200
    print("  ", asked)
    assert is_untouched(), f"the broken file was written: {mod.changes()}"
    assert "set_temp_variable = { temp_opinion = 3\n" in asked[-1][1], asked

    yield from load_shared(app, mod, SHARED)
    set_cost(app, owned(app, 1)[0], "7.5")
    asked.clear()
    app._save_all_trees()
    yield 1500
    print("  ", asked)
    assert is_untouched(), "Save All wrote the broken file"
    assert mod.changes()[SHARED] == (1, 1), mod.changes()

    write(text)
    app._export(to_mod=True)
    yield 1200
    print("  ", mod.changes())
    assert mod.changes() == {UKRAINE: (1, 1), SHARED: (1, 1)}, mod.changes()


def check_695b(app, mod):
    """Load All names each file with an unmatched brace, and the line."""
    yield from load(app, mod)
    path = mod.path(SHARED2)
    with open(path, encoding="utf-8", newline="") as file:
        text = file.read()
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.write(text.rstrip()[:-1])
    yield from import_tree(app, mod, FRANCE)
    chosen["path"] = mod.path(FOCUS)
    app._load_all_trees()
    app.update()
    window = windows(app)[-1]
    button(window, "All Shared+Joint").invoke()
    asked.clear()
    button(window, "Load Selected").invoke()
    yield 2500
    message = asked[-1][1].partition("There is an unmatched")[2]
    print("  ", len(app.workspace.extra_trees), "trees:", message)
    assert "\n  01_EU_USoE_shared.txt: shared_focus = {" in message, asked
    assert message.count(".txt: ") == 1, message


KOREA = FOCUS + "05_south_korea.txt"


def named(app, name):
    return next(f for f in owned(app, 0) if f.name == name)


def drag_card(app, focus, dx, dy):
    """Drag a card with the mouse by dx, dy cells."""
    app._editor_chrome.zoom(1 / app.zoom)
    app._center_on_focus(focus.id)
    yield 700
    start, end = app.w2c(focus.x, focus.y), app.w2c(focus.x + dx, focus.y + dy)
    app.cv.event_generate("<Motion>", x=start[0], y=start[1])
    app.cv.event_generate("<ButtonPress-1>", x=start[0], y=start[1])
    for part in (0.3, 0.7, 1):
        x, y = (int(a + (b - a) * part) for a, b in zip(start, end, strict=True))
        app.cv.event_generate("<B1-Motion>", x=x, y=y)
        app.update()
    app.cv.event_generate("<ButtonRelease-1>", x=int(end[0]), y=int(end[1]))
    app.update()


def changed_lines(app, mod, rel):
    ours = Path(mod.path(rel)).read_text(encoding="utf-8-sig").splitlines()
    theirs = (mod.original / rel).read_text(encoding="utf-8-sig").splitlines()
    pairs = [(a.strip(), b.strip()) for a, b in zip(theirs, ours, strict=False)]
    return [pair for pair in pairs if pair[0] != pair[1]]


def check_701(app, mod):
    """Focuses between two cells stand there, and a drag keeps the decimals."""
    yield from load(app, mod)
    yield from import_tree(app, mod, FRANCE)
    china, mistakes = named(app, "FRA_befriend_china"), named(
        app, "FRA_Reconize_Mistakes"
    )
    print("   places:", (china.x, china.y), (mistakes.x, mistakes.y))
    assert (china.x, china.y, mistakes.x, mistakes.y) == (70, 4.5, 70, 6)
    app._select(china)
    app.update()
    assert app._fv_y.get() == "4.5"
    if SHOTS:
        app._editor_chrome.zoom(1 / app.zoom)
        app._center_on_focus(china.id)
        yield 1500
        shot("701_france")
    yield from drag_card(app, china, 1, 0)
    yield 700
    if SHOTS:
        shot("701_dragged")
    assert (china.x, china.y, mistakes.x, mistakes.y) == (71, 4.5, 70, 6)
    app._export(to_mod=True)
    yield 1200
    print("   written:", changed_lines(app, mod, FRANCE))
    assert mod.changes() == {FRANCE: (2, 2)}, mod.changes()
    assert changed_lines(app, mod, FRANCE) == [("x = 0", "x = 1"), ("x = 0", "x = -1")]
    app._undo()
    app._export(to_mod=True)
    yield 1200
    assert mod.changes() == {}, mod.changes()

    yield from import_tree(app, mod, KOREA)
    yield 1500
    names = [
        i.message for i in app._validation_issues if i.code == "position_collision"
    ]
    print("   collisions:", names)
    assert not names
    posco = named(app, "KOR_posco_india")
    assert (posco.x, posco.y) == (53, 10.3)
    app._select(posco)
    app._editor_chrome.zoom(1 / app.zoom)
    app._center_on_focus(posco.id)
    yield 1500
    if SHOTS:
        shot("701_korea")
    app._export(to_mod=True)
    yield 1200
    assert mod.changes() == {}, mod.changes()


def check_701b(app, mod):
    """A project of an older version leaves those places in the file alone."""
    import json

    project = os.path.join(tempfile.mkdtemp(), "korea.json")
    yield from load(app, mod)
    yield from import_tree(app, mod, KOREA)
    chosen["path"] = project
    app._save_as()
    yield 700
    data = json.loads(Path(project).read_text(encoding="utf-8"))
    assert data["workspace"]["main_tree"].pop("decimals") is True
    # As that version read them: both numbers are 0 when one has a decimal.
    focuses = {f["id"]: f for f in data["workspace"]["focuses"]}
    names = {f["name"]: f for f in focuses.values()}
    lost = {
        f.id for f in app.focuses.values() if isinstance(f._raw_gx + f._raw_gy, float)
    }

    def place(focus):
        dx, dy = (0, 0) if focus["id"] in lost else (focus["_raw_gx"], focus["_raw_gy"])
        above = names.get(focus.get("relative_position_id") or "")
        x, y = place(above) if above else (0, 0)
        return x + dx, y + dy

    moved = {number: place(focus) for number, focus in focuses.items()}
    for number, focus in focuses.items():
        focus["x"], focus["y"] = moved[number]
        focus["_build_gx"], focus["_build_gy"] = moved[number]
        if number in lost:
            for key in ("_raw_gx", "_raw_gy", "_rel_dx", "_rel_dy"):
                focus[key] = 0
    Path(project).write_text(json.dumps(data), encoding="utf-8")
    app._load()
    yield 1200
    posco = named(app, "KOR_posco_india")
    print("   lost:", len(lost), "shown at", (posco.x, posco.y))
    assert len(lost) == 13 and (posco.x, posco.y) == (55, 9)
    app._export(to_mod=True)
    yield 1200
    assert mod.changes() == {}, mod.changes()
    # Apply refuses an edit where two focuses stand in one place (#702).
    free = app.focuses.position_free
    set_cost(
        app, next(f for f in owned(app, 0) if free(f.x, f.y, except_id=f.id)), "7.25"
    )
    app._export(to_mod=True)
    yield 1200
    print("   written:", changed_lines(app, mod, KOREA))
    assert mod.changes() == {KOREA: (1, 1)}, mod.changes()


NETHERLANDS, BENELUX = FOCUS + "05_netherlands.txt", FOCUS + "03_benelux_shared.txt"


def check_720(app, mod):
    """An offset for the country isn't added to a place in the file."""
    yield from load(app, mod)
    yield from import_tree(app, mod, NETHERLANDS)
    chosen["path"] = mod.path(BENELUX)
    app._load_extra_tree("joint")
    yield 1200

    def union():
        return next(f for f in owned(app, 1) if f.name == "BNL_benelux_union_treaty")

    print("   on the canvas:", (union().x, union().y))
    assert (union().x, union().y) == (130, 0)
    app._select(union())
    tab = app._code_tab
    tab.open()
    tab.follow()
    shown = tab.text.get("1.0", "end")
    print(
        "   Code tab:",
        [
            line.strip()
            for line in shown.splitlines()
            if " x =" in line.replace("\t", " ")
        ],
    )
    tab.edit_button.invoke()
    tab.text.delete("1.0", "end")
    tab.text.insert("1.0", shown.replace("cost = 10", "cost = 9"))
    tab.edit_button.invoke()
    app.update()
    assert (union().cost, union().x, union().y) == (9, 130, 0)
    app._export_extra_tree(1)
    yield 1500
    print("   written:", changed_lines(app, mod, BENELUX), mod.changes())
    code_ok = mod.changes().get(BENELUX) == (1, 1)
    app._undo()
    app._export_extra_tree(1)
    yield 1500
    print("   after Undo:", mod.changes())

    app._select(union())
    app._duplicate_focus()
    yield 700
    app._export_extra_tree(1)
    yield 1500
    text = Path(mod.path(BENELUX)).read_text(encoding="utf-8-sig")
    block = text.partition("id = BNL_benelux_union_treaty_copy")[2][:400]
    place = [
        line.strip()
        for line in block.splitlines()
        if line.strip()[:3] in ("x =", "y =", "off")
    ]
    print("   the copy:", place)
    assert code_ok, "the edit of the cost has changed the position"
    assert place[0] == "x = 61", "the copy has the offset twice"


def check_702(app, mod):
    """Save Changes saves an edit of a focus that shares its cell with another."""
    yield from load(app, mod)
    yield from import_tree(app, mod, NETHERLANDS)
    focus = named(app, "HOL_rita_verdonk")
    here = [f.name for f in app.focuses.values() if (f.x, f.y) == (focus.x, focus.y)]
    print("   in that cell:", here)
    assert len(here) == 2
    app._select(focus)
    app._focus_editor.open()
    yield 500
    app._fv_cost.set("3")
    asked.clear()
    button(app._focus_editor.window, "Save Changes").invoke()
    yield 300
    print("   asked:", asked, "cost:", focus.cost, app._fv_cost.get())
    assert not asked
    assert (focus.cost, app._fv_cost.get()) == (3, "3")
    app._export(to_mod=True)
    yield 1200
    print("   written:", changed_lines(app, mod, NETHERLANDS))
    # The export also names a focus that has no text in the mod.
    assert mod.changes()[NETHERLANDS] == (1, 1), mod.changes()


def check_pictures(app, mod):
    """The tree shows its icons, and a picture of the window for a look."""
    yield from load(app, mod)
    yield from import_tree(app, mod, FRANCE)
    focus = next(f for f in app.focuses.values() if f.name == "FRA_PS")
    app._select(focus)
    app._editor_chrome.zoom(8)
    app._center_on_focus(focus.id)
    yield 3000
    images = [i for i in app.cv.find_all() if app.cv.type(i) == "image"]
    print("   pictures on the canvas:", len(images))
    if SHOTS:
        shot("france")
    assert len(images) > 5


MONEY = "common/scripted_effects/00_money_system.txt"
MONEY_TEXTS = "common/scripted_localisation/01_money_scripted_localisation.txt"
MONEY_LOC = "localisation/english/MD_money_l_english.yml"


def income_field(window, label):
    """The field below this label in the Add Income window."""
    widgets = list(walk(window))
    start = next(
        number
        for number, w in enumerate(widgets)
        if isinstance(w, tk.Label) and w["text"].strip() == label
    )
    return next(w for w in widgets[start:] if isinstance(w, (tk.Entry, tk.Text)))


def add_income(window, **values):
    """Fill in the Add Income window, press Save, and return what it asks and shows."""
    labels = {
        "idea": "Idea / Spirit ID",
        "tag": "Country Tag",
        "variable": "Variable Name",
        "amount": "Amount / Multiplier",
        "key": "Tooltip Key",
        "text": "Tooltip Display Text",
    }
    for name, value in values.items():
        put(income_field(window, labels[name]), value)
    asked.clear()
    button(window, "Save").invoke()
    yield 1500
    boxes = [w for w in walk(window) if isinstance(w, tk.Text)]
    shown = [box.get("1.0", "end-1c") for box in boxes if box.winfo_ismapped()]
    return list(asked), [text for text in shown if text.startswith("── Money")]


def check_662(app, mod):
    """Add Income writes an income whose ID is part of another one, on its own line."""
    yield from load(app, mod)
    app._additional_income_wizard()
    yield 700
    window = windows(app)[-1]
    if SHOTS:
        shot("662_open")
    questions, shown = yield from add_income(window)
    print("   asked:", questions)
    assert mod.changes() == {}, (mod.changes(), questions, shown)
    assert questions and not shown, (questions, shown)

    bad = (
        ("UKR other income", "0.05"),
        ("UKR_other_income", "abc def"),
        ("UKR_other_income", "0,05"),
        ("UKR_other_income", "5%"),
    )
    for variable, amount in bad:
        questions, shown = yield from add_income(
            window,
            idea="UKR_azovsteel",
            variable=variable,
            amount=amount,
            key="UKR_azovsteel_income_TT",
            text="",
        )
        print("   asked:", questions)
        assert mod.changes() == {}, (variable, amount, mod.changes())
        assert questions and not shown, (questions, shown)

    # A name that isn't a variable of the mod, then a spirit that the mod doesn't have.
    answers["askyesno"] = False
    for idea, amount in (("UKR_azovsteel", "abc"), ("UKR_grain_deal", "0.05")):
        questions, shown = yield from add_income(window, idea=idea, amount=amount)
        print("   asked:", questions)
        assert mod.changes() == {}, mod.changes()
        assert len(questions) == 1 and not shown, (questions, shown)
    answers["askyesno"] = True

    before = (mod.root / MONEY_LOC).read_text(encoding="utf-8-sig")
    incomes = (
        ("UKR_azovsteel1", "0.05"),
        ("UKR_azovsteel", "0.004"),
        ("UKR_kleptocracy", "gdp_total"),
    )
    for idea, amount in incomes:
        questions, [shown] = yield from add_income(
            window,
            idea=idea,
            variable="UKR_other_income",
            amount=amount,
            key=f"{idea}_income_TT",
        )
        assert not questions, questions
        assert "skipped" not in shown and "❌" not in shown, shown
        if SHOTS:
            shot(f"662_{idea}")
    money = (mod.root / MONEY).read_text(encoding="utf-8")
    texts = (mod.root / MONEY_TEXTS).read_text(encoding="utf-8")
    loc = (mod.root / MONEY_LOC).read_text(encoding="utf-8-sig")
    entries = ""
    for idea, amount in incomes:
        block = (
            f"\tif = {{\n\t\tlimit = {{ has_idea = {idea} }}\n"
            f"\t\tset_variable = {{ UKR_other_income = {amount} }}\n"
        )
        assert money.count(block) == 1, idea
        assert len(re.findall(rf"name = additional_income_summary_{idea}\n", texts)) == 1
        entries += f"[additional_income_summary_{idea}]"
    last = "[additional_income_KOR_samsung_phone_sales_gain]"
    assert loc == before.replace(f'{last}"', f'{last}{entries}"'), "the tooltip"
    print("   changed:", mod.changes())
    text = "localisation/english/UKR_azovsteel1_l_english.yml"
    text = (mod.root / text).read_text(encoding="utf-8-sig")
    line = '"$$[?UKR_other_income|+3] from §Y$UKR_azovsteel1$§!\\n"'
    assert f" UKR_azovsteel1_income_TT: {line}\n" in text, text

    # The same income once more: nothing changes.
    changed = mod.changes()
    questions, [shown] = yield from add_income(window)
    assert "skipped" in shown and mod.changes() == changed, (shown, mod.changes())


CHECKS = {
    name.removeprefix("check_"): function
    for name, function in list(globals().items())
    if name.startswith("check_")
}


# --- running them -------------------------------------------------------------


def shot(name):
    """Save a picture of the screen; a system that refuses it isn't a failure."""
    path = os.path.join(SHOTS, f"{sys.platform}_{name}.png")
    os.makedirs(SHOTS, exist_ok=True)
    try:
        if sys.platform == "darwin":
            subprocess.run(["screencapture", "-x", path], check=False, timeout=20)
        elif sys.platform == "win32":
            from PIL import ImageGrab

            ImageGrab.grab().save(path)
        else:
            subprocess.run(["import", "-window", "root", path], check=False, timeout=20)
    except Exception as error:  # pylint: disable=broad-exception-caught
        print("   no picture:", error)


def run_one(name: str, mod: Mod) -> None:
    sys.path[:0] = [str(ROOT), str(ROOT / "src")]
    sys.meta_path[:] = [f for f in sys.meta_path if "editable" not in repr(f).lower()]
    import hoi4cm.ui.tasks as tasks

    running, lock = [0], threading.Lock()
    original = tasks.get_executor

    class Counting:
        """Counts the background jobs, so that a check can wait for them."""

        def __init__(self, inner):
            self._inner = inner

        def submit(self, function, *args, **kwargs):
            with lock:
                running[0] += 1
            future = self._inner.submit(function, *args, **kwargs)

            def done(_future):
                with lock:
                    running[0] -= 1

            future.add_done_callback(done)
            return future

        def __getattr__(self, attribute):
            return getattr(self._inner, attribute)

    tasks.get_executor = lambda owner=None: Counting(original(owner))

    def answer(kind):
        def ask(title="", message="", **_kwargs):
            asked.append((kind, f"{title}: {message}"[:9000]))
            if title == "Generate focus icon declarations?":
                return False
            return answers.get(kind, "ok")

        return ask

    for kind in ("showinfo", "showwarning", "showerror", *answers):
        setattr(messagebox, kind, answer(kind))
    for kind in ("askopenfilename", "asksaveasfilename", "askdirectory"):
        setattr(filedialog, kind, lambda **_kwargs: chosen["path"])
    filedialog.askopenfilenames = lambda **_kwargs: (chosen["path"],)

    import hoi4cm.app as module

    module.App._run_startup_prompts = lambda self: None
    app = module.App()
    app.geometry("1280x800+0+0")
    app.update()
    steps = CHECKS[name](app, mod)

    def finish(code):
        sys.stdout.flush()
        os._exit(code)

    def advance():
        try:
            settle = next(steps)
        except StopIteration as stop:
            if stop.value:
                print("RESULT", stop.value)
            finish(0)
        except BaseException:  # pylint: disable=broad-exception-caught
            traceback.print_exc(file=sys.stdout)
            print("asked:", asked[-4:])
            if SHOTS:
                shot(f"failed_{name}")
            finish(1)
        else:
            wait(settle / 1000, time.monotonic())

    def wait(settle, quiet_since):
        now = time.monotonic()
        if running[0] > 0:
            quiet_since = now
        if now - quiet_since >= settle:
            app.after(1, advance)
        else:
            app.after(20, lambda: wait(settle, quiet_since))

    app.after(500, advance)
    app.mainloop()


def smoke(program: str) -> int:
    """The same call as in the workflows, with the result in the log."""
    result = subprocess.run([program, "--smoke-test"], timeout=90, check=False)
    print("smoke test:", program, "exit code", result.returncode)
    return result.returncode


def start(program: str) -> int:
    """Start the download like a user, see that it stays open, close it again."""
    home = tempfile.mkdtemp()
    env = dict(os.environ, HOME=home, USERPROFILE=home)
    on_windows = sys.platform == "win32"
    process = subprocess.Popen([program], env=env, start_new_session=not on_windows)
    time.sleep(20)
    shot("download")
    code = process.poll()
    print("after 20 s:", "still open" if code is None else f"closed with {code}")
    if code is None and on_windows:
        kill = ["taskkill", "/T", "/F", "/PID", str(process.pid)]
        subprocess.run(kill, check=False)
    elif code is None:
        os.killpg(process.pid, signal.SIGTERM)
    return 0 if code is None else 1


def main() -> int:
    if sys.argv[1] in ("--smoke", "--start"):
        action = smoke if sys.argv[1] == "--smoke" else start
        return action(os.path.abspath(sys.argv[2]))
    mod = Mod(sys.argv[1], sys.argv[2])
    if "--one" in sys.argv:
        run_one(sys.argv[-1], mod)
        return 0
    failed = []
    env = dict(os.environ)
    for name in sys.argv[3:] or list(CHECKS):
        mod.reset()
        home = tempfile.mkdtemp()
        Path(home, ".hoi4_focus_maker.json").write_text("{}", encoding="utf-8")
        env.update(HOME=home, USERPROFILE=home, PYTHONUTF8="1")
        started = time.monotonic()
        try:
            result = subprocess.run(
                [sys.executable, SCRIPT, *sys.argv[1:3], "--one", name],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=150,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            code, text = result.returncode, result.stdout
        except subprocess.TimeoutExpired as late:
            code, text = "timeout", late.stdout or ""
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
        lines = [line for line in text.splitlines() if "[DEBUG]" not in line]
        env["PROJECT"] = next(
            (x.removeprefix("RESULT ") for x in lines if x.startswith("RESULT ")),
            env.get("PROJECT", ""),
        )
        seconds = time.monotonic() - started
        title = (CHECKS[name].__doc__ or name).splitlines()[0]
        result = "ok    " if code == 0 else "FAILED"
        print(f"{result} {name}: {title}  {seconds:.0f} s")
        notes = [line for line in lines if line.startswith("   ") and ":" in line]
        for line in lines if code else notes:
            print("      ", line[:400])
        sys.stdout.flush()
        if code:
            failed.append(name)
    mod.reset()
    print(f"{sys.platform}: {len(failed)} failed {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
