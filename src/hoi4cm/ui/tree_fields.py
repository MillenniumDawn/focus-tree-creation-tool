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
        self.cfp_x.set("" if metadata.cfp_x is None else str(metadata.cfp_x))
        self.cfp_y.set("" if metadata.cfp_y is None else str(metadata.cfp_y))

    def _store_tree_id(self, *_event: str) -> None:
        self._app.workspace.main_tree.metadata.tree_id = self.tree_id.get()

    def _store_cfp(self, name: str) -> None:
        text = getattr(self, name).get().strip()
        try:
            value = int(text) if text else None
        except ValueError:
            return  # Half typed, such as a lone minus sign: keep the last number.
        setattr(self._app.workspace.main_tree.metadata, name, value)


__all__ = ["TreeFields"]
