"""Round-trip file-scope scalar declarations separately from wrapper fields."""

import re
from collections.abc import Iterator

FILE_CONSTANTS_KEY = "#file_constants"
_NAME = re.compile(r"@[A-Za-z0-9_.:-]+")
# The "@" comes first, because ``re`` skips to a literal many times faster than it
# looks behind every character.
_DECLARATION = re.compile(r"(?P<name>@(?<![^\s{}]@)[A-Za-z0-9_.:-]+)\s*=\s*")
_LITERAL = re.compile(r'"[^"]*"|[^\s{}="#]+')


def file_constants(comment_mask: str, structure: str) -> list[list[str]]:
    """Use aligned comment/quote masks; braces in a literal cannot set the scope."""
    declarations = []
    depth = counted = 0
    for match in _DECLARATION.finditer(structure):
        start = match.start()
        depth += structure.count("{", counted, start) - structure.count(
            "}", counted, start
        )
        counted = start
        if depth == 0 and (literal := _LITERAL.match(comment_mask, match.end())):
            declarations.append([match["name"], literal.group()])
    return declarations


def stored_constants(entries: object) -> Iterator[tuple[str, str]]:
    """Project metadata may be edited externally; emit only whole scalar tokens."""
    if not isinstance(entries, (tuple, list)):
        return
    for pair in entries:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        name, literal = pair
        if (
            isinstance(name, str)
            and _NAME.fullmatch(name)
            and isinstance(literal, str)
            and _LITERAL.fullmatch(literal)
        ):
            yield name, literal
