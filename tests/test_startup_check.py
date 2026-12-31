"""The release smoke check must propagate Tk startup failures."""

import tkinter as tk
from unittest.mock import Mock

import pytest

from hoi4cm.ui.startup_check import check_tk_startup


def test_check_tk_startup_propagates_missing_tcl(monkeypatch):
    def missing_tcl():
        raise tk.TclError("missing init.tcl")

    monkeypatch.setattr("hoi4cm.ui.startup_check.tk.Tk", missing_tcl)
    with pytest.raises(tk.TclError, match="missing init.tcl"):
        check_tk_startup()


def test_check_tk_startup_propagates_a_picture_that_cannot_be_shown(monkeypatch):
    root = Mock()
    monkeypatch.setattr("hoi4cm.ui.startup_check.tk.Tk", lambda: root)
    monkeypatch.setattr("hoi4cm.ui.startup_check.ttk.Label", Mock())
    missing = ModuleNotFoundError("No module named 'PIL._tkinter_finder'")
    monkeypatch.setattr(
        "hoi4cm.ui.startup_check.ImageTk.PhotoImage", Mock(side_effect=missing)
    )
    with pytest.raises(ModuleNotFoundError, match="_tkinter_finder"):
        check_tk_startup()
    root.destroy.assert_called_once()
