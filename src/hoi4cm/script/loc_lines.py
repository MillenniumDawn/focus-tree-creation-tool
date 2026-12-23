"""The key of a localisation line, matched one way by everything that reads one."""

import re

# `KEY:0 "text"` up to the opening quote. HOI4 reads a key with or without
# indentation (#583). Event keys can hold spaces, and `#` starts a comment.
LOC_KEY = r'[ \t]*(?P<key>[^\s"#][^"\r\n]*?)(?::\d*:?)?[ \t]*"'
_LOC_KEY_RE = re.compile(rf"^{LOC_KEY}", re.MULTILINE)


def loc_key(line: str) -> str | None:
    """The key ``line`` defines, or None for a header, comment or blank line."""
    match = _LOC_KEY_RE.match(line)
    return match["key"] if match else None


def loc_keys(text: str) -> set[str]:
    """Every key defined in a localisation file's ``text``."""
    # `^` matches only after LF, so CR-only files need normalizing first.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return {match["key"] for match in _LOC_KEY_RE.finditer(text)}


__all__ = ["LOC_KEY", "loc_key", "loc_keys"]
