"""Small lookups and checks over a set of focuses."""

from __future__ import annotations

from collections.abc import Iterable

from hoi4cm.models import Focus


def group_focuses_by_tree(focuses: Iterable[Focus]) -> dict[int, list[Focus]]:
    groups: dict[int, list[Focus]] = {}
    for focus in focuses:
        groups.setdefault(focus.tree_idx, []).append(focus)
    return groups


def build_focus_name_lookup(focuses: Iterable[Focus]) -> dict[str, Focus]:
    lookup: dict[str, Focus] = {}
    for focus in focuses:
        lookup.setdefault(focus.name, focus)
    return lookup


def prefix_rename_problem(names: Iterable[str], old: str, new: str) -> tuple[int, str]:
    """Return how many ids a prefix rename changes, and why it is refused.

    The reason is ``""`` when the rename can go ahead. It is ``"empty_from"``,
    ``"empty_to"``, ``"unchanged"``, ``"no_match"`` or ``"duplicate"`` (a new id
    equals another focus's id) otherwise.
    """
    if not old:
        return 0, "empty_from"
    if not new:
        return 0, "empty_to"
    if new == old:
        return 0, "unchanged"
    names = set(names)
    renamed = {name for name in names if name.startswith(old)}
    if not renamed:
        return 0, "no_match"
    kept = names - renamed
    if any(new + name[len(old) :] in kept for name in renamed):
        return len(renamed), "duplicate"
    return len(renamed), ""
