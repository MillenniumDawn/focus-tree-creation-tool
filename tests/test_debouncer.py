"""Headless tests for hoi4cm.ui.widgets.Debouncer with controlled scheduling."""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from hoi4cm.ui.widgets import Debouncer


class ControlledWidget:
    """Records ``after`` jobs so a test decides when time passes."""

    def __init__(self) -> None:
        self.jobs: dict[str, Callable[[], object]] = {}
        self.destroy_handlers: list[Callable[[Any], object]] = []
        self._next = 0

    def after(self, _ms, fn):
        self._next += 1
        job = f"after#{self._next}"
        self.jobs[job] = fn
        return job

    def after_cancel(self, job):
        del self.jobs[job]

    def bind(self, sequence, fn, add=None):
        assert sequence == "<Destroy>"
        assert add == "+"
        self.destroy_handlers.append(fn)

    def elapse(self) -> None:
        jobs, self.jobs = self.jobs, {}
        for fn in jobs.values():
            fn()

    def destroy(self, widget=None) -> None:
        event = SimpleNamespace(widget=self if widget is None else widget)
        for handler in self.destroy_handlers:
            handler(event)


def test_burst_of_calls_runs_once_with_the_final_state() -> None:
    widget = ControlledWidget()
    text = {"value": ""}
    runs: list[str] = []
    search = Debouncer(widget, 300, lambda: runs.append(text["value"]))

    for typed in ("b", "be", "bet", "beta"):
        text["value"] = typed
        search("PY_VAR0", "", "write")

    assert len(widget.jobs) == 1
    widget.elapse()
    assert runs == ["beta"]


def test_cancel_drops_the_pending_call() -> None:
    widget = ControlledWidget()
    runs: list[int] = []
    search = Debouncer(widget, 300, lambda: runs.append(1))

    search()
    search.cancel()
    search.cancel()

    assert not widget.jobs
    widget.elapse()
    assert not runs


def test_destroying_the_widget_cancels_but_a_child_does_not() -> None:
    widget = ControlledWidget()
    runs: list[int] = []
    search = Debouncer(widget, 300, lambda: runs.append(1))

    search()
    widget.destroy(widget=object())
    assert widget.jobs

    widget.destroy()
    assert not widget.jobs
    widget.elapse()
    assert not runs
