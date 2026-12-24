"""Title and description lookup for existing wizard content."""

import json
import os
import re
import threading
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from hoi4cm.core.paths import read_file_with_encoding
from hoi4cm.mod.context import find_loc_files
from hoi4cm.models import Focus
from hoi4cm.script.loc_lines import LOC_KEY

_VALUE_RE = re.compile(rf'^{LOC_KEY}(?P<value>.*)"', re.MULTILINE)


def _decoded(value: str) -> str:
    """``value`` with its escapes decoded, as the wizards encode it when saving."""
    try:
        return str(json.loads(f'"{value}"'))
    except ValueError:
        return value


def lookup_localisation(
    mod_root: str | None, identifier: str, *, language: str = "english"
) -> tuple[str, str]:
    """Return the first nonempty title and description in discovery order."""
    name = description = ""
    for path in find_loc_files(mod_root, language=language):
        try:
            source, _encoding = read_file_with_encoding(path)
            if source is None:
                continue
            for match in _VALUE_RE.finditer(source):
                key, value = match["key"], _decoded(match["value"])
                if key == identifier and not name:
                    name = value
                elif key == f"{identifier}_desc" and not description:
                    description = value
            if name and description:
                break
        except OSError, ValueError, UnicodeDecodeError:
            pass
    return name, description


def read_localisation(
    mod_root: str | None, *, language: str = "english"
) -> dict[str, str]:
    """Map every key in the mod's configured-language files to its decoded text.

    The first definition in discovery order wins. Values are decoded so a
    ``json.dumps`` export writes back the text the file held.
    """
    return _read_loc_files(find_loc_files(mod_root, language=language))


def _read_loc_files(paths: Iterable[str]) -> dict[str, str]:
    from hoi4cm.focus_tree.loc import parse_loc_values

    values: dict[str, str] = {}
    for path in paths:
        try:
            source, _encoding = read_file_with_encoding(path)
        except OSError, ValueError, UnicodeDecodeError:
            continue
        for key, value in parse_loc_values(source).items():
            values.setdefault(key, value)
    return values


@dataclass(frozen=True)
class LocDefinition:
    """Where a key's text is, and the text."""

    path: str
    value: str


class LocFinder:
    """Find the files that define some keys, remembering earlier answers.

    The answers are dropped when any localisation file changes. Reading a large
    mod takes about 0.1 s, or 0.6 s for many keys, so use it off the Tk thread.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stamp: object = None
        self._asked: set[str] = set()
        self._found: dict[str, LocDefinition] = {}

    def find(
        self,
        mod_root: str | None,
        keys: Collection[str],
        *,
        language: str = "english",
        exclude: str | None = None,
    ) -> dict[str, LocDefinition]:
        """Each key's definition outside the file ``exclude``.

        A file in a ``replace`` folder wins over the others, as in the game.
        """
        from hoi4cm.focus_tree.loc import find_loc_values

        wanted = set(keys)
        if not mod_root or not wanted:
            return {}
        skip = os.path.normcase(os.path.normpath(exclude)) if exclude else ""
        paths = [
            path
            for path in find_loc_files(mod_root, language=language)
            if os.path.normcase(os.path.normpath(path)) != skip
        ]
        paths.sort(key=lambda path: "replace" not in _folders(path, mod_root))
        with self._lock:
            stamp = tuple((path, _file_stamp(path)) for path in paths)
            if stamp != self._stamp:
                self._stamp, self._asked, self._found = stamp, set(), {}
            unasked = wanted - self._asked
            missing = set(unasked)
            for path in paths:
                if not missing:
                    break
                try:
                    text, _encoding = read_file_with_encoding(path)
                except OSError:
                    continue
                for key, value in find_loc_values(text or "", missing).items():
                    self._found[key] = LocDefinition(path, value)
                    missing.discard(key)
            self._asked |= unasked
            return {key: self._found[key] for key in wanted if key in self._found}

    def known_keys(
        self,
        mod_root: str | None,
        loc_path: str | None,
        keys: Collection[str],
        *,
        language: str = "english",
    ) -> set[str] | None:
        """The keys in ``loc_path``, plus those of ``keys`` another file defines.

        None when ``loc_path`` can't be read, so there is nothing to check.
        """
        from hoi4cm.focus_tree.validate import collect_loc_keys_from_file

        known = collect_loc_keys_from_file(loc_path)
        if known is None:
            return None
        missing = set(keys) - known
        return known | set(
            self.find(mod_root, missing, language=language, exclude=loc_path)
        )


def hydrate_focuses_from_mod(
    mod_root: str | None,
    focuses: Collection[Focus],
    *,
    language: str = "english",
    exclude: str | None = None,
) -> None:
    """Fill in names and descriptions that only other files of the mod hold."""
    from hoi4cm.focus_tree.loc import focus_loc_keys

    blank = [focus for focus in focuses if not (focus.loc_name and focus.desc)]
    found = LocFinder().find(
        mod_root, focus_loc_keys(blank), language=language, exclude=exclude
    )
    for focus in blank:
        if not focus.loc_name and focus.name in found:
            focus.loc_name = found[focus.name].value
        if not focus.desc and f"{focus.name}_desc" in found:
            focus.desc = found[f"{focus.name}_desc"].value


def _folders(path: str, mod_root: str) -> list[str]:
    return os.path.dirname(os.path.relpath(path, mod_root)).casefold().split(os.sep)


def _file_stamp(path: str) -> tuple[int, int] | None:
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size


def localisation_root(mod_root: str | None, source_path: str) -> str:
    """The mod root whose localisation an imported script file uses.

    The nearest ancestor of ``source_path`` (up to five levels) with a
    ``localisation`` folder is the file's own mod. A file outside any mod
    uses the loaded mod, then the ``<mod>/<folder>/<file>`` layout.
    """
    folder = os.path.dirname(os.path.abspath(source_path))
    for _ in range(5):
        if os.path.isdir(os.path.join(folder, "localisation")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    if mod_root:
        return mod_root
    return os.path.dirname(os.path.dirname(os.path.abspath(source_path)))


def read_import_localisation(
    yml_paths: Sequence[str],
    mod_root: str | None,
    source_path: str,
    *,
    language: str = "english",
) -> dict[str, str]:
    """Decoded localisation for an import; slow, so call it off the Tk thread.

    Localisation files the user picked alongside the script are read alone;
    otherwise every configured-language file of :func:`localisation_root`.
    The first definition wins either way.
    """
    if yml_paths:
        return _read_loc_files(yml_paths)
    return read_localisation(
        localisation_root(mod_root, source_path), language=language
    )
