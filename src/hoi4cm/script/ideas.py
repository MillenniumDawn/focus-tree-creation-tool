"""Walk the spirits of a parsed ``common/ideas`` file."""

from __future__ import annotations

from collections.abc import Iterator, Mapping

__all__ = ["find_idea_block", "iter_idea_blocks"]


def _child_blocks(value: object) -> Iterator[tuple[str, dict[str, object]]]:
    """Yield ``(key, child)`` for every block child, expanding repeated keys.

    The parser returns a key that appears more than once as a list.
    """
    if not isinstance(value, dict):
        return
    for key, child in value.items():
        for block in child if isinstance(child, list) else (child,):
            if isinstance(block, dict):
                yield key, block


def iter_idea_blocks(
    parsed: Mapping[str, object],
) -> Iterator[tuple[str, str, dict[str, object]]]:
    """Yield ``(slot, idea_id, block)`` for each idea in a parsed ideas file.

    A file can hold several ``ideas`` blocks, such as when a spirit was added to
    a slot the file lacked, and a slot can repeat inside one.
    """
    ideas = parsed.get("ideas")
    for ideas_block in ideas if isinstance(ideas, list) else (ideas,):
        for slot, slot_block in _child_blocks(ideas_block):
            for idea_id, block in _child_blocks(slot_block):
                if not idea_id.startswith("_"):
                    yield slot, idea_id, block


def find_idea_block(
    parsed: Mapping[str, object], slot: str, idea_id: str
) -> dict[str, object] | None:
    """Return the first block for ``idea_id`` in ``slot``, or ``None``."""
    return next(
        (
            block
            for block_slot, block_id, block in iter_idea_blocks(parsed)
            if block_slot == slot and block_id == idea_id
        ),
        None,
    )
