"""Raw title and description lookup for existing wizard content."""

import os
import re
from collections.abc import Iterable, Sequence

from hoi4cm.core.paths import read_file_with_encoding
from hoi4cm.mod.context import find_loc_files
from hoi4cm.script.loc_lines import LOC_KEY

_VALUE_RE = re.compile(rf'^{LOC_KEY}(?P<value>.*)"', re.MULTILINE)


def lookup_localisation(
    mod_root: str | None, identifier: str, *, language: str = "english"
) -> tuple[str, str]:
    """Return the first nonempty raw title and description in discovery order."""
    name = description = ""
    for path in find_loc_files(mod_root, language=language):
        try:
            source, _encoding = read_file_with_encoding(path)
            if source is None:
                continue
            for match in _VALUE_RE.finditer(source):
                key, value = match["key"], match["value"]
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
