"""Read event declarations without confusing calls, strings, or comments for IDs."""

import re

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
    tokens = [
        m.group()
        for m in _EVENT_TOKEN.finditer(source)
        if not m.group().startswith("#")
    ]
    depth = 0
    for token in tokens:
        if token.startswith('"') and not token.endswith('"', 1):
            raise ValueError("events file contains an unterminated quoted string")
        if token == "{":
            depth += 1
        elif token == "}":
            depth -= 1
            if depth < 0:
                raise ValueError("events file contains unbalanced braces")
    if depth:
        raise ValueError("events file contains unbalanced braces")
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
