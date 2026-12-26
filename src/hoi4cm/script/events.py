"""Read event declarations without confusing calls, strings, or comments for IDs."""

import re
from collections import Counter
from collections.abc import Iterator

from hoi4cm.core.paths import convert_newlines
from hoi4cm.script.syntax import match_brace, unmatched_brace

_EVENT_TYPES = (
    "country_event",
    "news_event",
    "state_event",
    "unit_leader_event",
    "character_event",
    "operative_leader_event",
)
_EVENT_TOKEN = re.compile(r'#[^\r\n]*|"[^"]*"?|[{}=]|[^\s{}="#]+')


def event_tokens(source: str) -> list[str]:
    """Tokenize event script without stripping quotes; reject incomplete input."""
    tokens = [token for token in _EVENT_TOKEN.findall(source) if token[0] != "#"]
    depth = 0
    for token in tokens:
        if token == "{":
            depth += 1
        elif token == "}":
            depth -= 1
            if depth < 0:
                break
    # A string without its closing quote takes up the rest of the file.
    open_string = tokens and tokens[-1][0] == '"' and not tokens[-1].endswith('"', 1)
    if depth or open_string:
        line = unmatched_brace(convert_newlines(source, "\n"))
        raise ValueError(f"this line has an unmatched brace or quote:\n{line}")
    return tokens


def event_definition_ids(source: str) -> list[str]:
    """Return direct scalar IDs of top-level event definitions in source order."""
    tokens = event_tokens(source)
    ids: list[str] = []
    depth = 0
    in_event = False
    for i, token in enumerate(tokens):
        if token == "{":
            if depth == 0:
                in_event = (
                    i >= 2 and tokens[i - 1] == "=" and tokens[i - 2] in _EVENT_TYPES
                )
            depth += 1
        elif token == "}":
            depth -= 1
        elif in_event and depth == 1 and token == "id" and i + 2 < len(tokens):
            value = tokens[i + 2]
            if tokens[i + 1] == "=" and value not in ("{", "}", "="):
                ids.append(value[1:-1] if value.startswith('"') else value)
    return ids


_RAW_SCRIPT_TOKEN_RE = re.compile(
    r'#[^\n]*|"[^"]*"?|(?P<punct>[{}=])|(?P<bare>[^\s{}="#]+)'
)


def raw_assignments(source: str) -> Iterator[tuple[str, str, int, int]]:
    """Yield top-level assignments with their exact raw value spans."""
    position = 0
    depth = 0
    while match := _RAW_SCRIPT_TOKEN_RE.search(source, position):
        token = match.group()
        if token.startswith("#"):
            position = match.end()
            continue
        if depth == 0 and match.group("bare"):
            equals = _RAW_SCRIPT_TOKEN_RE.search(source, match.end())
            while equals and equals.group().startswith("#"):
                equals = _RAW_SCRIPT_TOKEN_RE.search(source, equals.end())
            value = (
                _RAW_SCRIPT_TOKEN_RE.search(source, equals.end())
                if equals and equals.group() == "="
                else None
            )
            while value and value.group().startswith("#"):
                value = _RAW_SCRIPT_TOKEN_RE.search(source, value.end())
            if value:
                if value.group() == "{":
                    close = match_brace(source, value.start())
                    end = min(close + 1, len(source))
                    yield token, source[value.start() : end], match.start(), end
                    position = end
                    continue
                yield token, value.group(), match.start(), value.end()
                position = value.end()
                continue
        if token == "{":
            depth += 1
        elif token == "}":
            depth = max(0, depth - 1)
        position = match.end()


class EventIndex:
    """Where a file's event definitions stand, found in one pass."""

    def __init__(self, source: str) -> None:
        self._source = source
        self._spans: dict[str, list[tuple[int, int]]] = {}
        for name, _value, start, end in raw_assignments(source):
            if name in _EVENT_TYPES:
                for event_id in event_definition_ids(source[start:end]):
                    self._spans.setdefault(event_id, []).append((start, end))

    def find(self, event_id: str, written: str) -> tuple[int, int] | None:
        """The start and end of ``event_id``, or None when it isn't there.

        If there are several definitions, it is the one most like ``written``.
        """
        lines = Counter(written.splitlines())

        def likeness(span: tuple[int, int]) -> tuple[int, int]:
            # Others can have added any number of lines, so those only break a tie.
            there = Counter(self._source[slice(*span)].splitlines())
            return (there & lines).total(), -(there - lines).total()

        return max(self._spans.get(event_id, []), key=likeness, default=None)
