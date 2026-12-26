"""Events of the Event Maker: import, IDs, autosave and defaults."""

from __future__ import annotations

import itertools
import string
import textwrap
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from typing import Any

from hoi4cm.core import convert_newlines, read_existing_file
from hoi4cm.core.app_config import AppConfig
from hoi4cm.mod import read_import_localisation
from hoi4cm.script.events import raw_assignments
from hoi4cm.script.syntax import parse_block, tokenize
from hoi4cm.wizards import _generators
from hoi4cm.wizards._readers import block_contents, read_code, read_statements
from hoi4cm.wizards._texts import KnownTexts

# An option of an event: its name, text, effects, AI chance and AI modifiers.
type Option = dict[str, str]
type Texts = Mapping[str, str]

_DEFAULT_NAMESPACE = "my_namespace"
_DEFAULT_PICTURE = "GFX_report_event_generic_handshake"
_DEFAULT_PICTURE_SIZES = {"country": (210, 176), "news": (397, 165)}


@dataclass(eq=False)
class EventRecord:
    """An event, with the values of its form fields. Autosave keeps all of them."""

    eid: str
    etype: str = "country_event"
    title_text: str = ""
    desc_text: str = ""
    # "" means the standard <eid>.t and <eid>.d, which follow the ID.
    title_key: str = ""
    desc_key: str = ""
    picture: str = _DEFAULT_PICTURE
    major: bool = False
    fire_once: bool = False
    triggered: bool = False
    hidden: bool = False
    mtth_days: str = ""
    mtth_months: str = ""
    trigger_code: str = ""
    immediate: str = ""
    options: list[Option] = field(default_factory=list)
    # The script an imported event was read from, and its file. See `keep_source`.
    source: dict[str, str] | None = None
    # The texts the mod had for the event when it was last read or saved. None for an
    # event from an autosave of an older version.
    known_texts: KnownTexts | None = None

    @property
    def is_news(self) -> bool:
        return self.etype == "news_event"

    @property
    def picture_prefix(self) -> str:
        """How the names of pictures for this type of event start."""
        return "GFX_news_event_" if self.is_news else "GFX_report_event_"


def sample_event(eid: str) -> EventRecord:
    """A new event, filled in as an example."""
    return EventRecord(
        eid,
        title_text="My Event Title",
        desc_text="Describe what is happening in this event.",
        triggered=True,
        options=[
            {
                "name": f"{eid}.a",
                "text": "Option A",
                "effects": "add_political_power = 50",
                "ai_chance": "75",
                "ai_modifiers": "",
            }
        ],
    )


def only_sample(events: Sequence[EventRecord]) -> bool:
    """Whether the example the window starts with is the only event, untouched."""
    if len(events) != 1:
        return False
    event = events[0]
    return event.eid.startswith(f"{_DEFAULT_NAMESPACE}.") and vars(event) == vars(
        sample_event(event.eid)
    )


def next_event_id(used: Iterable[str], beside: str = "") -> str:
    """The first ID after all ``used`` ones in the namespace of ``beside``."""
    namespace = beside.partition(".")[0] or _DEFAULT_NAMESPACE
    numbers = (
        int(number)
        for name, _, number in (eid.partition(".") for eid in used)
        if name == namespace and number.isdecimal()
    )
    return f"{namespace}.{max(numbers, default=0) + 1}"


def new_option(event: EventRecord) -> Option:
    """An option with the first name after the event's ID that is free.

    The name is the localisation key of its text. So `<ID>.d` is taken, too, when it
    is the key of the event's description.
    """
    names = {key for key, _text in _generators.event_texts(event)}
    letters = string.ascii_lowercase
    endings = (
        *letters,
        *map("".join, itertools.product(letters, repeat=2)),
    )
    return {
        "name": next(
            name for end in endings if (name := f"{event.eid}.{end}") not in names
        ),
        "text": f"Option {len(event.options) + 1}",
        "effects": "",
        "ai_chance": "1",
        "ai_modifiers": "",
    }


def matching_events(events: Iterable[EventRecord], query: str) -> list[EventRecord]:
    """The events with ``query`` in their ID or title."""
    query = query.strip().lower()
    return [
        event
        for event in events
        if query in event.eid.lower() or query in event.title_text.lower()
    ]


def picture_size(config: AppConfig, event: EventRecord) -> tuple[int, int]:
    """How large the game shows the event's picture, going by the settings."""
    profiles = config.event_dim_profiles
    sizes = profiles.get(config.event_dim_active_profile, profiles.get("vanilla", {}))
    kind = "news" if event.is_news else "country"
    width, height = sizes.get(kind, _DEFAULT_PICTURE_SIZES[kind])
    return width, height


# Import


def import_events(path: str, mod_root: str | None, language: str) -> list[EventRecord]:
    """The events of a file, with their texts. Slow, so call it off the Tk thread."""
    raw, _encoding = read_existing_file(path, "event file could not be read")
    loc = read_import_localisation((), mod_root, path, language=language)
    events = read_events(convert_newlines(raw, "\n"), loc)
    for event in events:
        event.known_texts = _generators.event_texts(event)
        if event.source:
            event.source.update(file=path, id=event.eid)
    return events


def read_events(source: str, loc: Texts) -> list[EventRecord]:
    """The country and news events in a script.

    ``loc`` maps localisation keys to texts. The text of a key it lacks is blank.
    """
    events = []
    for etype, block, start, end in raw_assignments(source):
        if etype in ("country_event", "news_event") and block.startswith("{"):
            event = _read_event(etype, block, loc)
            event.source = _generators.imported_source(
                source[start:end], _generators.render_event_fields(event)
            )
            events.append(event)
    return events


def tie_event(event: EventRecord, path: str, script: str) -> None:
    """Remember that ``event`` was saved to ``path`` as ``script``.

    A later save then updates it there. The file can have more in the event, which
    others have added and the form doesn't show.
    """
    source = event.source or {}
    rendered = _generators.render_event_fields(event)
    if (source.get("text"), source.get("rendered")) != (script, rendered):
        source = _generators.imported_source(script, rendered)
    if source:
        event.source = {**source, "file": path, "id": event.eid}


def _read_event(etype: str, block: str, loc: Texts) -> EventRecord:
    values = parse_block(tokenize(block), 0)[0]
    parts = read_statements(block)
    eid = _scalar(values.get("id"))
    title_key, title_text = _read_text(values.get("title"), f"{eid}.t", loc)
    desc_key, desc_text = _read_text(values.get("desc"), f"{eid}.d", loc)
    mtth = values.get("mean_time_to_happen")
    if not isinstance(mtth, dict):
        mtth = {}
    options = [
        _read_option(value, loc)
        for key, value in parts
        if key == "option" and value.startswith("{")
    ]
    return EventRecord(
        eid,
        etype,
        title_text=title_text,
        desc_text=desc_text,
        title_key=title_key,
        desc_key=desc_key,
        picture=_scalar(values.get("picture"), _DEFAULT_PICTURE),
        major=values.get("major") == "yes",
        fire_once=values.get("fire_only_once") == "yes",
        triggered=values.get("is_triggered_only") == "yes",
        hidden=values.get("hidden") == "yes",
        mtth_days=_scalar(mtth.get("days")),
        mtth_months=_scalar(mtth.get("months")),
        trigger_code=read_code("trigger", parts),
        immediate=read_code("immediate", parts),
        # An event without options has no text for one either.
        options=options or [_read_option(f"{{ name = {eid}.a }}", {})],
    )


def _scalar(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _first_key(value: object) -> str:
    """The localisation key of a title or description.

    An event can have several, each with a trigger. The form shows the first one.
    """
    if isinstance(value, dict):
        value = value.get("text")
    if isinstance(value, list):
        return next(filter(None, map(_first_key, value)), "")
    return _scalar(value)


def _read_text(value: object, standard: str, loc: Texts) -> tuple[str, str]:
    """The key to store for a title or description, and its text.

    The ``standard`` key is stored as "", so that it follows the event's ID.
    """
    key = _first_key(value)
    return "" if key == standard else key, loc.get(key or standard, "")


def _without(script: str, keys: Collection[str]) -> str:
    """The script without the assignments that have fields of their own."""
    rest = []
    position = 0
    for key, _, start, end in raw_assignments(script):
        if key in keys:
            rest.append(script[position:start])
            position = end
    # The first line is on the same one as the brace, so it has another indentation.
    first, newline, lines = "".join([*rest, script[position:]]).partition("\n")
    return f"{first.strip()}{newline}{textwrap.dedent(lines)}".strip()


def _read_option(block: str, loc: Texts) -> Option:
    values = parse_block(tokenize(block), 0)[0]
    name = _scalar(values.get("name"), "opt")
    body = block_contents(block)
    parts = read_statements(block)
    # An option can have several AI chances. The form shows them as one.
    ai = dict(
        statement
        for key, value in parts
        if key == "ai_chance"
        for statement in (
            read_statements(value) if value.startswith("{") else [("base", value)]
        )
    )
    ai_key = "factor" if "factor" in ai and "base" not in ai else "base"
    option = {
        "name": name,
        "text": loc.get(name, ""),
        "effects": _without(body, ("name", "ai_chance")),
        "ai_chance": ai.get(ai_key, "1"),
        "ai_modifiers": _without(read_code("ai_chance", parts), (ai_key,)),
    }
    if ai_key == "factor":
        option["ai_key"] = ai_key
    return option


# Autosave


def restore_events(data: Any) -> list[EventRecord]:
    """The events of an autosave, or none when it is damaged."""
    known = {field.name for field in fields(EventRecord)}
    try:
        events = [
            EventRecord(**{key: saved[key] for key in known & saved.keys()})
            for saved in data
        ]
        for event in events:
            _complete_options(event)
    except AttributeError, KeyError, TypeError:
        return []
    return events


def _complete_options(event: EventRecord) -> None:
    """Add what an older version of the app did not read from the options of an event.

    These are the AI modifiers, and which AI chances are factors. They go into the
    source as well, or else they would count as an edit.
    """
    if all("ai_modifiers" in option for option in event.options):
        return
    source = event.source or {}
    versions = [read_events(source.get(key, ""), {}) for key in ("text", "rendered")]
    for loaded, shown in zip(*versions, strict=False):
        now_by_id = {
            id(before): now for before, now in _same_options(shown, event.options)
        }
        for before, read in _same_options(shown, loaded.options):
            now = now_by_id.get(id(before))
            if now is not None:
                added = {key: read[key] for key in read.keys() - now.keys()}
                before |= added
                now |= added
        source["rendered"] = _generators.render_event_fields(shown)
    for option in event.options:
        option.setdefault("ai_modifiers", "")


def _same_options(
    event: EventRecord, others: Iterable[Option]
) -> list[tuple[Option, Option]]:
    """The options of ``event`` with their counterparts in ``others``.

    Of several options with one name, those with the same effects belong together. The
    rest go by their order, but only when none is missing.
    """

    def content(option: Option) -> tuple[str, list[str]]:
        # A rendered option has a log line that the form doesn't show.
        return option["name"], _without(option["effects"], ("log",)).split()

    pairs = []
    left = list(event.options)
    rest = list(others)
    for option in event.options:
        same = (other for other in rest if content(other) == content(option))
        if other := next(same, None):
            pairs.append((option, other))
            left.remove(option)
            rest.remove(other)
    for name in dict.fromkeys(option["name"] for option in left):
        mine, theirs = (
            [option for option in side if option["name"] == name]
            for side in (left, rest)
        )
        if len(mine) == len(theirs):
            pairs += zip(mine, theirs, strict=True)
    return pairs
