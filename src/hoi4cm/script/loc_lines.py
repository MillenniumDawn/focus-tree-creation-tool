"""The lines of a localisation file, matched one way by everything that reads them."""

import json
import re

# `KEY:0 "text"` up to the opening quote. HOI4 reads a key with or without
# indentation (#583). Event keys can hold spaces, and `#` starts a comment.
LOC_KEY = r'[ \t]*(?P<key>[^\s"#][^"\r\n]*?)(?::\d*:?)?[ \t]*"'
_LOC_KEY_RE = re.compile(rf"^{LOC_KEY}", re.MULTILINE)
# The whole line. Its text can't continue on the next one.
LOC_VALUE_RE = re.compile(
    rf"^(?P<prefix>{LOC_KEY})"
    r'(?P<value>[^"\\\n]*+(?:\\.[^"\\\n]*+)*+)'
    r'(?P<suffix>".*)$',
    re.MULTILINE,
)
# `re` finds a literal such as `\n` much faster than the start of a line.
_FIRST_WORD_RE = re.compile(r'\n[ \t]*+([^ \t\r\n"#][^ \t\r\n":]*+)')


def loc_line(key: str, text: str) -> str:
    """The line that gives ``key`` its ``text``."""
    return f" {key}: {json.dumps(text, ensure_ascii=False)}"


def loc_key(line: str) -> str | None:
    """The key ``line`` defines, or None for a header, comment or blank line."""
    match = _LOC_KEY_RE.match(line)
    return match["key"] if match else None


def loc_keys(text: str) -> set[str]:
    """Every key defined in a localisation file's ``text``."""
    # `^` matches only after LF, so CR-only files need normalizing first.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return {match["key"] for match in _LOC_KEY_RE.finditer(text)}


def first_words(text: str) -> list[str]:
    """The first word of each line of ``text``, without blank lines and comments.

    A file that defines a key has a line starting with the first word of that key.
    Checking for it takes far less time than matching every line.
    """
    return _FIRST_WORD_RE.findall("\n" + text)


__all__ = [
    "LOC_KEY",
    "LOC_VALUE_RE",
    "first_words",
    "loc_key",
    "loc_keys",
    "loc_line",
]
