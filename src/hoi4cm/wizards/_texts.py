"""Saving the names and descriptions of a wizard's records to the mod.

Someone else can change the localisation files while a wizard is open. So a wizard
remembers the texts its records had when it last read or saved them, and a save writes
only the ones that are different now.
"""

from __future__ import annotations

import os
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field

from hoi4cm.core import read_existing_file
from hoi4cm.core.app_config import AppConfig
from hoi4cm.core.paths import separate_line_append
from hoi4cm.focus_tree.loc import rewrite_loc_values
from hoi4cm.mod import WorkspaceFiles, find_loc_definitions
from hoi4cm.script.loc_lines import loc_line

# A localisation key and its text.
type Text = tuple[str, str]
# Texts that can come from an autosave, which turns the pairs into lists.
type KnownTexts = Iterable[Sequence[str]]


@dataclass
class TextChanges:
    """What a save has to write, by localisation key.

    Records can share a key. Then the first change of its text counts.
    """

    new: dict[str, str] = field(default_factory=dict)
    edited: dict[str, str] = field(default_factory=dict)
    # Texts of records from the mod, when it isn't known which ones were edited.
    unsure: dict[str, str] = field(default_factory=dict)
    # Texts to write where the mod has none.
    defaults: dict[str, str] = field(default_factory=dict)

    def add(self, texts: Iterable[Text], known: KnownTexts | None) -> None:
        """Add the ``texts`` of a record that are not among the ``known`` ones.

        Those are the texts the mod had for it: none for a new record, and None when
        that isn't known.
        """
        pairs = {tuple(pair) for pair in known or ()}
        keys = {key for key, _text in pairs}
        for key, text in texts:
            if key in keys:
                if (key, text) not in pairs:
                    self.edited.setdefault(key, text)
            elif text.strip() and text != key:  # a key without a text shows as itself
                added = self.unsure if known is None else self.new
                added.setdefault(key, text)


def saved_texts(
    texts: Iterable[Text], known: KnownTexts | None, kept: Collection[str]
) -> list[Text]:
    """The known texts of a record after a save that left the ``kept`` keys alone.

    They still include the key of an option that was deleted, because the next new
    option gets the same one.
    """
    saved = [(key, text) for key, text in texts if key not in kept]
    keys = {key for key, _text in saved}
    return saved + [(key, text) for key, text in known or () if key not in keys]


def save_texts(
    wf: WorkspaceFiles,
    config: AppConfig,
    mod_root: str,
    name: str,
    changes: TextChanges,
    saved: list[str],
    *,
    selected: str = "",
    heading: str = "",
) -> list[str]:
    """Write ``changes`` to the localisation of the mod.

    An edited text replaces the definition that the game uses. A new one goes to the
    ``selected`` file, or else to the one for ``name``, below ``heading``. ``saved``
    gets a line for each file. Returns the new keys that the mod has another text for,
    which are left alone.
    """
    keys = {*changes.new, *changes.edited, *changes.unsure, *changes.defaults}
    if not keys:
        return []
    language = config.loc_target
    target = selected or os.path.join(
        mod_root, "localisation", language.dirname(), language.filename(name)
    )
    defined = find_loc_definitions(
        mod_root, keys, language=config.loc_language, also=target
    )

    def is_in_mod(key: str, text: str) -> bool:
        # Some forms drop the space around a text.
        return text.strip() in [found.value.strip() for found in defined.get(key, ())]

    new = {key: text for key, text in changes.new.items() if not is_in_mod(key, text)}
    edited = {
        key: text for key, text in changes.unsure.items() if not is_in_mod(key, text)
    } | changes.edited

    updates: dict[str, dict[str, str]] = {}
    for key, text in edited.items():
        if key in defined and defined[key][0].value != text:
            updates.setdefault(defined[key][0].path, {})[key] = text
    for path, values in updates.items():
        current, encoding = read_existing_file(
            path, f"localisation file could not be read: {path}"
        )
        wf.write_text(path, rewrite_loc_values(current, values), encoding=encoding)
        count = f"{len(values)} text{'s' if len(values) != 1 else ''}"
        saved.append(f"{shown_path(path, mod_root)}  ({count} updated)")

    lines = [
        loc_line(key, text)
        for key, text in (changes.defaults | new | edited).items()
        if key not in defined
    ]
    if lines:
        if selected and not os.path.isfile(selected):
            raise OSError("selected localisation file no longer exists")
        _append_lines(wf, target, language.header(), heading, lines)
        saved.append(f"{shown_path(target, mod_root)}  (+{len(lines)} keys)")
    return [key for key in new if key in defined and key not in edited]


def _append_lines(
    wf: WorkspaceFiles, path: str, header: str, heading: str, lines: list[str]
) -> None:
    """Add ``lines`` below ``heading`` to a localisation file, or start a new one."""
    if not os.path.isfile(path):
        wf.write_text(path, header + "\n", encoding="utf-8-sig")
    text, encoding = read_existing_file(path, "localisation file could not be read")
    if heading and heading not in text:
        lines = ["", f" {heading}", *lines]
    body = separate_line_append(text, "\n".join(lines) + "\n")
    wf.append_text(path, body, encoding=encoding)


def shown_path(path: str, mod_root: str) -> str:
    """``path`` for the summary of a save, relative to the mod if possible."""
    try:
        return os.path.relpath(path, mod_root)
    except ValueError:  # another drive on Windows
        return path
