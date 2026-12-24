"""Spell accented letters in plain ASCII, for IDs built from readable text."""

import unicodedata

# Letters with no accent to strip, so Unicode has no plain spelling for them.
_SPELLINGS = str.maketrans(
    {
        "ß": "ss",
        "Æ": "Ae",
        "æ": "ae",
        "Œ": "Oe",
        "œ": "oe",
        "Ø": "O",
        "ø": "o",
        "Đ": "D",
        "đ": "d",
        "Ð": "D",
        "ð": "d",
        "Ł": "L",
        "ł": "l",
        "Þ": "Th",
        "þ": "th",
        "ı": "i",
    }
)


def fold_accents(text: str) -> str:
    """``text`` with accents removed: ``Élysée`` becomes ``Elysee``.

    Only Latin letters change. Other scripts are returned as they are.
    """
    folded = []
    for char in text.translate(_SPELLINGS):
        plain = "".join(
            part
            for part in unicodedata.normalize("NFKD", char)
            if not unicodedata.combining(part)
        )
        folded.append(plain if plain.isascii() else char)
    return "".join(folded)


__all__ = ["fold_accents"]
