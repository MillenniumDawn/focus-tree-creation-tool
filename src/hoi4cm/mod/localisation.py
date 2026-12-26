"""Title and description lookup for existing wizard content."""

import json
import os
import re
import threading
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass

from hoi4cm.core.paths import read_file_with_encoding
from hoi4cm.mod.context import find_loc_files
from hoi4cm.models import Focus
from hoi4cm.script.loc_lines import LOC_KEY, LOC_VALUE_RE, first_words

_VALUE_RE = re.compile(rf'^{LOC_KEY}(?P<value>.*)"', re.MULTILINE)


def _decoded(value: str) -> str:
    """``value`` with its escapes decoded, as the wizards encode it when saving."""
    try:
        return str(json.loads(f'"{value}"'))
    except ValueError:
        return value


def _defining_lines(
    paths: Iterable[str],
    keys: Collection[str],
    pattern: re.Pattern[str] = LOC_VALUE_RE,
) -> Iterator[tuple[str, re.Match[str]]]:
    """The path and match of each line in the files that defines one of ``keys``.

    A file is read once its lines are needed, and skipped when that fails.
    """
    words = set(first_words("\n".join(keys)))
    for path in paths if words else ():
        try:
            text, _encoding = read_file_with_encoding(path)
        except OSError, ValueError:
            continue
        if text and not words.isdisjoint(first_words(text)):
            for match in pattern.finditer(text):
                if match["key"] in keys:
                    yield path, match


def lookup_localisation(
    mod_root: str | None, identifier: str, *, language: str = "english"
) -> tuple[str, str]:
    """Return the first nonempty title and description in discovery order."""
    name = description = ""
    paths = find_loc_files(mod_root, language=language)
    for _path, match in _defining_lines(
        paths, {identifier, f"{identifier}_desc"}, _VALUE_RE
    ):
        if match["key"] == identifier:
            name = name or _decoded(match["value"])
        else:
            description = description or _decoded(match["value"])
        if name and description:
            break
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


def _files_by_priority(mod_root: str, language: str) -> list[str]:
    """The localisation files, those in a ``replace`` folder first, as in the game."""
    return sorted(
        find_loc_files(mod_root, language=language),
        key=lambda path: "replace" not in _folders(path, mod_root),
    )


def find_loc_definitions(
    mod_root: str, keys: Collection[str], *, language: str = "english", also: str = ""
) -> dict[str, list[LocDefinition]]:
    """Every definition of ``keys`` in the mod. The game uses a key's first one.

    ``also`` is one more file to look in. It can be outside the mod, or missing.
    """
    paths = _files_by_priority(mod_root, language)
    if also and also not in paths:
        paths.append(also)
    found: dict[str, list[LocDefinition]] = {}
    for path, match in _defining_lines(paths, keys):
        definition = LocDefinition(path, _decoded(match["value"]))
        found.setdefault(match["key"], []).append(definition)
    return found


class LocFinder:
    """Find the files that define some keys, remembering earlier answers.

    The answers are dropped when any localisation file changes. Reading a large
    mod takes 0.1 to 0.5 s, so use it off the Tk thread.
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
        wanted = set(keys)
        if not mod_root or not wanted:
            return {}
        skip = os.path.normcase(os.path.normpath(exclude)) if exclude else ""
        paths = [
            path
            for path in _files_by_priority(mod_root, language)
            if os.path.normcase(os.path.normpath(path)) != skip
        ]
        with self._lock:
            stamp = tuple((path, _file_stamp(path)) for path in paths)
            if stamp != self._stamp:
                self._stamp, self._asked, self._found = stamp, set(), {}
            unasked = wanted - self._asked
            missing = set(unasked)
            for path, match in _defining_lines(paths, unasked):
                key = match["key"]
                if key in missing:
                    missing.remove(key)
                    self._found[key] = LocDefinition(path, _decoded(match["value"]))
                if not missing:
                    break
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
