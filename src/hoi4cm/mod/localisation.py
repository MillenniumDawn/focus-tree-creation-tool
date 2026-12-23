"""Raw title and description lookup for existing wizard content."""

import re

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
    from hoi4cm.focus_tree.loc import parse_loc_values

    values: dict[str, str] = {}
    for path in find_loc_files(mod_root, language=language):
        try:
            source, _encoding = read_file_with_encoding(path)
        except OSError, ValueError, UnicodeDecodeError:
            continue
        for key, value in parse_loc_values(source).items():
            values.setdefault(key, value)
    return values
