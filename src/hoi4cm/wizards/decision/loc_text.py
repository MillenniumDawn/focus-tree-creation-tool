"""How the Decision Maker shows localisation text, without Tk."""

from __future__ import annotations

import re
from collections.abc import Container, Iterator, Mapping

# A HOI4 text icon: £pol_power, £treasury|2, £map|$FRAME$ or £crypto£ (#578).
TEXT_ICON = re.compile(r"£[A-Za-z0-9_]+(?:\|(?:\d+|\$\w+\$))?£?")

_TOKEN = re.compile(
    r"(§[A-Za-z0-9!]"  # §Y §2 §!
    r"|\[([A-Z]{2,5})\](\S*)"  # [TAG], with the word right after it
    r"|\[([^\]]{1,80})\]"  # [any:token]
    r"|\$([^$]{1,40})\$"  # $key$
    r")"
)


def display_text(text: str) -> str:
    """Localisation text as the preview shows it, with real line breaks."""
    text = text.replace("\\n", "\n").replace("\\\\n", "\n")
    return text.rstrip("\\").strip()


def loc_text_height(text: str, wraplength: int) -> int:
    """Lines the preview reserves for a localisation string, from 2 to 12."""
    text = display_text(text)
    lines = text.count("\n") + len(text) // max(1, wraplength // 7 * 6)
    return min(max(2, lines), 12)


def strip_text_icons(text: str) -> str:
    """Drop text icons, and the space before each, for plain display."""
    return re.sub(r"\s*" + TEXT_ICON.pattern, "", text)


def strip_loc_codes(text: str) -> str:
    """Reduce a localisation string to one plain line for the record list."""
    text = text.replace("\\n", " ").replace("\n", " ")
    text = re.sub(r"§[A-Za-z0-9!]", "", text)  # §Y §2 §!
    text = strip_text_icons(text)  # £pol_power, £treasury|2
    text = re.sub(
        r"\$([^$]{1,40})\$",  # $2The Gas$ → The Gas
        lambda m: re.sub(r"^\d+", "", m.group(1)),
        text,
    )
    text = re.sub(r"\[([A-Z]{2,5})\](\S+)", r"\2", text)  # [TAG]Word → Word
    text = re.sub(r"\[([A-Z]{2,5}):[^\]]+\]", r"\1", text)  # [TAG:X] → TAG
    text = re.sub(r"\[[^\]]{1,80}\]", "", text)  # remaining [tokens]
    return text.strip()


def _token_name(inner: str, country_names: Mapping[str, str]) -> str:
    """What a ``[token]`` shows: the country of ``TAG:Func``, or how it starts."""
    scoped = re.match(r"([A-Z]{2,5})[:·\.]\w+", inner)
    if scoped is None:
        return inner[:20]
    tag = scoped.group(1)
    return country_names.get(tag) or tag


def loc_runs(
    text: str, color_codes: Container[str], country_names: Mapping[str, str]
) -> Iterator[tuple[str, str]]:
    """Split a localisation string into ``(text, style)`` runs, codes resolved.

    A style is ``base``, ``clr_X`` inside a §X color, ``scrloc`` for a [token]
    or ``var`` for a $key$. Codes outside ``color_codes``, such as §2, only
    disappear.
    """
    text = TEXT_ICON.sub("◆", text)  # a text icon shows as a placeholder
    colors = ["base"]
    end = 0
    for match in _TOKEN.finditer(text):
        if match.start() > end:
            yield text[end : match.start()], colors[-1]
        end = match.end()
        token, country, word, inner, key = match.groups()
        if token.startswith("§"):
            code = token[1:]
            if code == "!":
                if len(colors) > 1:
                    colors.pop()
            elif code in color_codes:
                colors.append(f"clr_{code}")
        elif country is not None:
            yield f"🏳 {country_names.get(country) or word or country}", "scrloc"
        elif inner is not None:
            yield _token_name(inner, country_names), "scrloc"
        else:
            # $2The Gas Pipeline$ → The Gas Pipeline
            yield re.sub(r"^\d+", "", key), "var"
    if end < len(text):
        yield text[end:], colors[-1]
