"""Switch the running app to another UI language without rebuilding any window.

``set_language`` reloads the strings, which covers everything built afterwards.
This module relabels what already exists: it finds the translation key behind
each widget label, menu entry, tab, heading, window title and tooltip that
still shows an old-language string, and swaps in that key's new string. A label
with ``{placeholders}`` is matched as a pattern, so "Focuses: 12" becomes
"Foki: 12". Text the user typed is never touched: entries, text boxes,
combobox values and canvas items are left alone, and the canvas redraws itself
in the new language.

Two keys can share a text in one language and differ in another ("Export" in
English is both "Export" and "Exportieren" in German). Each place remembers the
key it was matched to, so switching back and forth keeps its own wording.
"""

from __future__ import annotations

import re
import tkinter as tk
import weakref
from collections.abc import Hashable, Iterable, Mapping, MutableMapping
from dataclasses import dataclass, field
from string import Formatter
from tkinter import ttk
from typing import Any

from hoi4cm.core import i18n
from hoi4cm.core.logger import get_logger
from hoi4cm.ui.theming import walk
from hoi4cm.ui.widgets import Tooltip

log = get_logger("retranslate")

# The key each relabelled place was last matched to, by widget path and slot.
_WIDGET_KEYS: dict[Hashable, str] = {}
_TOOLTIP_KEYS: weakref.WeakKeyDictionary[Tooltip, str] = weakref.WeakKeyDictionary()


@dataclass
class Translation:
    """Old-language text to translation keys, and each key's new text."""

    exact: dict[str, list[str]] = field(default_factory=dict)
    patterns: list[tuple[re.Pattern[str], list[str]]] = field(default_factory=list)
    new: dict[str, str] = field(default_factory=dict)

    def __call__(
        self,
        text: str,
        slot: Hashable | None = None,
        memory: MutableMapping[Any, str] | None = None,
    ) -> str | None:
        """The new text for *text*, or None when it is not an old UI string.

        With a *slot*, the key it matched last time wins over the others that
        share its text, and the key matched now is stored in *memory*.
        Padding around a label, as in ``"   " + tr(...)``, and a trailing
        symbol, as in ``tr(...) + " ▸"``, are kept as they were.
        """
        if memory is None:
            memory = _WIDGET_KEYS
        core = text.strip()
        # Exact text first, padded or not, then patterns: a pattern tried on
        # padded text takes the padding and nearby words into a field, which
        # turned "  Nouvel arbre de focus" into "  Nouvel arbre de Fokusse".
        for patterns in (False, True):
            new = self._core(text, slot, memory, patterns)
            if new is not None:
                return new
            if core and core != text:
                new = self._core(core, slot, memory, patterns)
                if new is not None:
                    return _keep_padding(text, core, new)
        if not core:
            return None
        # A trailing marker, as in "Advanced settings ▸", is not translated.
        head, _, tail = core.rpartition(" ")
        if not head or any(char.isalnum() for char in tail):
            return None
        head = head.rstrip()
        for patterns in (False, True):
            new = self._core(head, slot, memory, patterns)
            if new is not None:
                return _keep_padding(text, head, new)
        return None

    def _core(
        self,
        text: str,
        slot: Hashable | None,
        memory: MutableMapping[Any, str],
        patterns: bool,
    ) -> str | None:
        if not patterns:
            keys = self.exact.get(text)
            return None if keys is None else self.new[_pick(keys, slot, memory)]
        for pattern, keys in self.patterns:
            match = pattern.fullmatch(text)
            if match:
                template = self.new[_pick(keys, slot, memory)]
                try:
                    return template.format(**match.groupdict())
                except KeyError, IndexError, ValueError:
                    return None
        return None


def _keep_padding(text: str, core: str, new: str) -> str:
    """*text* with *core* swapped for *new*, keeping what surrounds it."""
    start = text.index(core)
    return text[:start] + new + text[start + len(core) :]


def remember(widget: tk.Misc, key: str) -> None:
    """Record that *widget*'s text comes from *key*, for text other keys share."""
    _WIDGET_KEYS[(str(widget), "text")] = key


def _pick(
    keys: list[str], slot: Hashable | None, memory: MutableMapping[Any, str]
) -> str:
    """The key this slot matched before if it is a candidate, else the first."""
    key = keys[0]
    if slot is not None:
        remembered = memory.get(slot)
        if remembered in keys:
            key = remembered
        memory[slot] = key
    return key


def _pattern(template: str) -> tuple[re.Pattern[str], int] | None:
    """A regex matching *template* once formatted, and its literal length.

    Fields become named groups; a repeated field must repeat its value. Returns
    None for a template with no fields, positional fields, or too little
    literal text to tell it apart from an arbitrary string.
    """
    parts: list[str] = []
    seen: set[str] = set()
    literal = 0
    try:
        parsed = list(Formatter().parse(template))
    except ValueError:
        return None
    if not any(name is not None for _, name, _, _ in parsed):
        return None
    for text, name, _spec, _conv in parsed:
        parts.append(re.escape(text))
        literal += len(text.strip())
        if name is None:
            continue
        if not name.isidentifier():
            return None
        parts.append(f"(?P={name})" if name in seen else f"(?P<{name}>.*?)")
        seen.add(name)
    if literal < 2:
        return None
    return re.compile("".join(parts), re.DOTALL), literal


def _plain_fields(template: str) -> str:
    """*template* with format specs and conversions dropped from its fields.

    Matched values are strings, so ``{count:,}`` must format as ``{count}``.
    """
    out = []
    for text, name, _spec, _conv in Formatter().parse(template):
        out.append(text.replace("{", "{{").replace("}", "}}"))
        if name is not None:
            out.append("{" + name + "}")
    return "".join(out)


def _unchanged(
    key: str, old: Mapping[str, str], new: Mapping[str, str], english: Mapping[str, str]
) -> bool:
    return old.get(key, english.get(key)) == new.get(key, english.get(key))


def build_translation(
    old: Mapping[str, str], new: Mapping[str, str], english: Mapping[str, str]
) -> Translation:
    """Pair each key's text in *old* with its text in *new*.

    A key missing from a locale reads as English, as ``tr`` shows it. Keys
    whose text does not change stay in: their text may be another key's old
    text ("Name:" is German for both "Name:" and "name:"). Candidates for one
    text put keys whose text changes first, then sorted key order, so the
    result does not depend on file order.
    """
    result = Translation()
    by_pattern: dict[str, tuple[int, re.Pattern[str], list[str]]] = {}
    for key in sorted(english.keys() | old.keys() | new.keys()):
        before = old.get(key, english.get(key))
        after = new.get(key, english.get(key))
        if not isinstance(before, str) or not isinstance(after, str):
            continue
        compiled = _pattern(before)
        if compiled is None:
            result.exact.setdefault(before, []).append(key)
            result.new[key] = after
            continue
        try:
            result.new[key] = _plain_fields(after)
        except ValueError:
            continue
        if before in by_pattern:
            by_pattern[before][2].append(key)
        else:
            regex, literal = compiled
            by_pattern[before] = (literal, regex, [key])
    # Without a remembered key, a key whose text changes beats one that stays:
    # it is the likelier label, and leaves less of the old language showing.
    for keys in [*result.exact.values(), *(entry[2] for entry in by_pattern.values())]:
        keys.sort(key=lambda k: _unchanged(k, old, new, english))
    # The most specific pattern first, so "{a} of {b}" never eats a longer one.
    ordered = sorted(by_pattern.values(), key=lambda entry: -entry[0])
    result.patterns = [(regex, keys) for _, regex, keys in ordered]
    return result


def _swap_text(get, set_, translate: Translation, slot: Hashable) -> None:
    try:
        current = get()
    except tk.TclError:
        return
    new = translate(str(current), slot)
    if new is not None:
        set_(new)


def retranslate_widget(widget: tk.Misc, translate: Translation) -> None:
    """Relabel one widget and, for menus, notebooks and trees, its parts."""
    path = str(widget)
    if isinstance(widget, (tk.Tk, tk.Toplevel)):
        _swap_text(widget.title, widget.title, translate, (path, "title"))
    if isinstance(widget, tk.Menu):
        last = widget.index("end")
        for index in range(0 if last is None else last + 1):
            if widget.type(index) in ("separator", "tearoff"):
                continue
            _swap_text(
                lambda i=index: widget.entrycget(i, "label"),
                lambda new, i=index: widget.entryconfigure(i, label=new),
                translate,
                (path, "label", index),
            )
        return
    if isinstance(widget, ttk.Notebook):
        for tab in widget.tabs():
            _swap_text(
                lambda t=tab: widget.tab(t, "text"),
                lambda new, t=tab: widget.tab(t, text=new),
                translate,
                (path, "tab", str(tab)),
            )
        return
    if isinstance(widget, ttk.Treeview):
        for column in ("#0", *widget.cget("columns")):
            _swap_text(
                lambda c=column: widget.heading(c, "text"),
                lambda new, c=column: widget.heading(c, text=new),
                translate,
                (path, "heading", column),
            )
        return
    try:
        # A label bound to a variable shows the variable, which its owner sets.
        if str(widget.cget("textvariable")):
            return
    except tk.TclError:
        pass
    _swap_text(
        lambda: widget.cget("text"),
        lambda new: widget.configure({"text": new}),
        translate,
        (path, "text"),
    )


def retranslate_tree(
    root: tk.Misc,
    translate: Translation,
    tooltips: Iterable[Tooltip] | None = None,
) -> int:
    """Relabel every widget under *root* and every tooltip; return widgets seen."""
    count = 0
    for widget in walk(root):
        try:
            retranslate_widget(widget, translate)
        except tk.TclError:
            log.debug("skipped a widget destroyed mid-retranslate", exc_info=True)
        count += 1
    for tip in list(Tooltip.live if tooltips is None else tooltips):
        new = translate(str(tip.text), tip, _TOOLTIP_KEYS)
        if new is not None:
            tip.text = new
    return count


def switch_language(root: tk.Misc, lang: str) -> tuple[bool, Translation]:
    """Make *lang* current and relabel *root*'s live widgets to match.

    Returns whether the choice was saved to the config file, and the
    translation, for strings the caller keeps outside any widget.
    """
    old = dict(i18n.I18N_STRINGS)
    saved = i18n.set_language(lang)
    translate = build_translation(old, i18n.I18N_STRINGS, i18n.load_strings("en"))
    retranslate_tree(root, translate)
    return saved, translate


__all__ = [
    "Translation",
    "build_translation",
    "remember",
    "retranslate_tree",
    "retranslate_widget",
    "switch_language",
]
