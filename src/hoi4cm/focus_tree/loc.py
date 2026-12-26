"""Build the localisation .yml text for exported focuses.

Pure string building: no file I/O. The caller reads the existing loc file (if
any) and writes the result back; see ``app.py``'s ``_export``.
"""

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from hoi4cm.script.loc_lines import LOC_VALUE_RE

from .identifiers import checked_focus_names


@dataclass(frozen=True)
class _LocSpec:
    display_name: str
    header_name: str
    directory: str
    filename_suffix: str


_LOC_SPECS = {
    "english": _LocSpec("English", "l_english", "english", "l_english"),
    "french": _LocSpec("French", "l_french", "french", "l_french"),
    "german": _LocSpec("German", "l_german", "german", "l_german"),
    "spanish": _LocSpec("Spanish", "l_spanish", "spanish", "l_spanish"),
    "braz_por": _LocSpec(
        "Brazilian Portuguese", "l_braz_por", "braz_por", "l_braz_por"
    ),
    "polish": _LocSpec("Polish", "l_polish", "polish", "l_polish"),
    "russian": _LocSpec("Russian", "l_russian", "russian", "l_russian"),
    "japanese": _LocSpec("Japanese", "l_japanese", "japanese", "l_japanese"),
    "simp_chinese": _LocSpec(
        "Simplified Chinese",
        "l_simp_chinese",
        "simp_chinese",
        "l_simp_chinese",
    ),
}

LOC_LANGUAGE_NAMES = {
    language: spec.display_name for language, spec in _LOC_SPECS.items()
}


@dataclass(frozen=True)
class LocTarget:
    """Resolve HOI4 localisation headers, directories, and filenames."""

    language: str = "english"

    def __post_init__(self):
        language = str(self.language or "").strip().lower()
        if language not in _LOC_SPECS:
            language = "english"
        object.__setattr__(self, "language", language)

    @property
    def display_name(self):
        return _LOC_SPECS[self.language].display_name

    def header(self):
        return f"{_LOC_SPECS[self.language].header_name}:"

    def dirname(self):
        return _LOC_SPECS[self.language].directory

    def filename(self, stem):
        return f"{stem}_{_LOC_SPECS[self.language].filename_suffix}.yml"


_HEADER_RE = re.compile(r"^\ufeff?[ \t]*l_(\w+):", re.MULTILINE)


def loc_file_language(path: str, text: str | None = "") -> str:
    """The language that a localisation file is for, or "" when nothing says so.

    Its name says it, or else the first header in its ``text``.
    """
    name = path.casefold()
    for language, spec in _LOC_SPECS.items():
        if name.endswith(f"_{spec.filename_suffix}.yml"):
            return language
    header = _HEADER_RE.search(text or "")
    return header[1].casefold() if header else ""


def parse_loc_values(text: str | None) -> dict[str, str]:
    """Decode quoted localisation values, skipping malformed entries."""
    values: dict[str, str] = {}
    for match in LOC_VALUE_RE.finditer(text or ""):
        value = match["value"]
        if "\\" in value:  # most texts have no escapes to decode
            try:
                value = json.loads(f'"{value}"')
            except json.JSONDecodeError:
                continue
        values[match["key"]] = value
    return values


def hydrate_focus_localization(text, focuses):
    """Apply matching title and description keys from localization *text*."""
    values = parse_loc_values(text)
    for focus in focuses:
        loc_key = focus.name
        if loc_key in values:
            focus.loc_name = values[loc_key]
        desc_key = f"{loc_key}_desc"
        if desc_key in values:
            focus.desc = values[desc_key]


def focus_loc_keys(focuses):
    """The name and description keys of ``focuses``."""
    return {key for focus in focuses for key in (focus.name, f"{focus.name}_desc")}


def focus_texts(focuses) -> dict[str, str]:
    """The names and descriptions of ``focuses`` by key, without the blank ones."""
    texts = {}
    for focus in focuses:
        if title := (getattr(focus, "loc_name", "") or "").strip():
            texts[focus.name] = title
        if focus.desc:
            texts[f"{focus.name}_desc"] = focus.desc
    return texts


def rewrite_loc_values(text: str, values: Mapping[str, str]) -> str:
    """``text`` with the quoted text of each key in ``values`` replaced."""

    def rewrite(match):
        key = match["key"]
        if key not in values:
            return match.group(0)
        escaped = json.dumps(values[key], ensure_ascii=False)[1:-1]
        return match["prefix"] + escaped + match["suffix"]

    return LOC_VALUE_RE.sub(rewrite, text)


def changed_loc_values(focuses, defined: Mapping[str, str]) -> dict[str, str]:
    """Focus names and descriptions that differ from their ``defined`` text.

    Blank focus text never counts as a change, nor do spaces around a title.
    """
    changed = {}
    for focus in focuses:
        title = (getattr(focus, "loc_name", "") or "").strip()
        if title and focus.name in defined and defined[focus.name].strip() != title:
            changed[focus.name] = title
        key = f"{focus.name}_desc"
        if focus.desc and key in defined and defined[key] != focus.desc:
            changed[key] = focus.desc
    return changed


def build_loc_yml(
    existing_text,
    focuses,
    country_tag,
    *,
    language="english",
    defined_elsewhere: Collection[str] = (),
    unedited: Collection[str] = (),
):
    """Return ``(new_text, changed_count)`` for the focus-tree loc .yml.

    ``existing_text`` is the current file contents, or ``None`` if the file
    doesn't exist yet. ``focuses`` contributes a localized or title-cased name
    key and a ``_desc`` key per focus (falling back to a generated sentence
    when the focus has no ``desc``). ``country_tag`` names the section header.

    A missing key is appended. Existing title and ``_desc`` keys are rewritten
    in place when their non-empty focus values differ from the value already
    on that line, apart from spaces around a title. Blank values never
    overwrite a hand edit. A key in ``defined_elsewhere`` has its text in another
    file and is never added. One that is ``unedited`` stays as it is, even when the
    file no longer has it. Returns ``(None, 0)`` when nothing needs to change — the
    caller should skip the write.
    """
    focuses = tuple(focuses)
    exported_names = checked_focus_names(focuses)
    existing_values = {}
    if existing_text is not None:
        for m in LOC_VALUE_RE.finditer(existing_text):
            existing_values[m.group("key")] = m.group("value")

    to_add = {}
    to_update = {}
    for f in focuses:
        loc_name = (getattr(f, "loc_name", "") or "").strip()
        title = loc_name or f.name.replace("_", " ").title()
        desc = f.desc if f.desc else f"Complete the {title} national focus."
        loc_key = exported_names[f.name]
        if loc_key not in existing_values:
            if loc_key not in defined_elsewhere:
                to_add[loc_key] = title
        elif loc_name:
            escaped = json.dumps(loc_name, ensure_ascii=False)[1:-1]
            if existing_values[loc_key].strip() != escaped:
                to_update[loc_key] = loc_name

        desc_key = f"{loc_key}_desc"
        if desc_key not in existing_values:
            if desc_key not in defined_elsewhere:
                to_add[desc_key] = desc
        elif f.desc:
            escaped = json.dumps(f.desc, ensure_ascii=False)[1:-1]
            if existing_values[desc_key] != escaped:
                to_update[desc_key] = f.desc

    for key in unedited:
        to_add.pop(key, None)
        to_update.pop(key, None)
    if not to_add and not to_update:
        return None, 0

    target = LocTarget(language)
    base = existing_text if existing_text is not None else ""
    if target.header() not in base:
        base = target.header() + "\n" + base
    if base and not base.endswith("\n"):
        base += "\n"

    if to_update:
        base = rewrite_loc_values(base, to_update)

    needs_header = f"##########Focuses - {country_tag}##########" not in base
    addition = []
    if to_add and needs_header:
        addition.append(f"\n ##########Focuses - {country_tag}##########\n")
    for k, v in to_add.items():
        addition.append(f" {k}: {json.dumps(v, ensure_ascii=False)}\n")
    return base + "".join(addition), len(to_add) + len(to_update)
