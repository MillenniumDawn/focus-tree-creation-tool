"""Entry variables for the main tree's id and continuous focus position."""

from __future__ import annotations

import tkinter as tk
from typing import Any


class TreeFields:
    """Shows three main-tree values and writes what is typed to the workspace.

    The workspace is the only place that holds the values. Read them there.
    """

    def __init__(self, app: Any) -> None:
        self._app = app
        self.tree_id = tk.StringVar(app)
        self.cfp_x = tk.StringVar(app)
        self.cfp_y = tk.StringVar(app)
        self.show()
        self.tree_id.trace_add("write", self._store_tree_id)
        self.cfp_x.trace_add("write", lambda *_event: self._store_cfp("cfp_x"))
        self.cfp_y.trace_add("write", lambda *_event: self._store_cfp("cfp_y"))

    def show(self) -> None:
        """Fill the entries after something else changed the main tree."""
        metadata = self._app.workspace.main_tree.metadata
        self.tree_id.set(metadata.tree_id)
        self.cfp_x.set(_position_text(metadata.cfp_x))
        self.cfp_y.set(_position_text(metadata.cfp_y))

    def _store_tree_id(self, *_event: str) -> None:
        metadata = self._app.workspace.main_tree.metadata
        text = self.tree_id.get()
        if text != metadata.tree_id:
            self._keep_for_undo()
            metadata.tree_id = text

    def _store_cfp(self, name: str) -> None:
        metadata = self._app.workspace.main_tree.metadata
        text = getattr(self, name).get().strip()
        if text == _position_text(getattr(metadata, name)):
            return
        self._keep_for_undo()
        try:
            value = int(text) if text else None
        except ValueError:
            return  # Half typed, such as a lone minus sign: keep the last number.
        setattr(metadata, name, value)

    def _keep_for_undo(self) -> None:
        """Make the typing a step for Undo, also when it isn't stored.

        Everything until the focus leaves the field is one step.
        """
        self._app._push_undo(
            "edit tree settings", touched_ids=(), run="tree settings", tree_fields=True
        )


def _position_text(value: int | None) -> str:
    return "" if value is None else str(value)


__all__ = ["TreeFields"]
