from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Executor, Future
from typing import cast

from ui_fakes import AppFake

from hoi4cm.ui.lifecycle import (
    ApplicationLifecycle,
    DaemonThreadPoolExecutor,
    TclInterpreter,
)


class _FakeTk:
    def call(self, *args: object) -> object:
        return ()


class FakeTkOwner:
    def __init__(self) -> None:
        self.exists = True
        self.tk = cast(TclInterpreter, _FakeTk())
        self.callbacks: dict[str, Callable[[], None]] = {}
        self.cancelled: list[str] = []

    def after(self, milliseconds: int, callback: Callable[[], None]) -> str:
        identifier = f"after-{len(self.callbacks)}"
        self.callbacks[identifier] = callback
        return identifier

    def after_cancel(self, identifier: str) -> None:
        self.cancelled.append(identifier)
        self.callbacks.pop(identifier, None)

    def winfo_exists(self) -> int:
        return int(self.exists)

    def bind(
        self,
        sequence: str,
        callback: Callable[[object], None],
        add: str | None = None,
    ) -> object:
        return None


class _RecordingTk(_FakeTk):
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def call(self, *args: object) -> object:
        self.calls.append(args)
        if args[:2] == ("after", "info"):
            return ("after-7",)
        return ()


class FakeExecutor(Executor):
    def __init__(self) -> None:
        self.shutdown_calls: list[tuple[bool, bool]] = []

    def submit(self, fn, /, *args, **kwargs):
        future = Future()
        future.set_result(fn(*args, **kwargs))
        return future

    def shutdown(self, wait=True, *, cancel_futures=False) -> None:
        self.shutdown_calls.append((wait, cancel_futures))


def test_shared_host_after_uses_unique_tk_ids_and_callback_arguments() -> None:
    owner = AppFake()
    called: list[str] = []
    first = AppFake.after(owner, 0, called.append, "cancelled")
    second = AppFake.after(owner, 0, called.append, "kept")
    owner.after_cancel(first)
    third = AppFake.after(owner, 0, called.append, "last")
    assert len({first, second, third}) == 3
    assert all(isinstance(identifier, str) for identifier in (first, second, third))

    owner.flush()

    assert called == ["kept", "last"]
    assert not owner._after_callbacks


def test_close_sweep_cancels_untracked_after_jobs_at_interpreter_level() -> None:
    tk_ = _RecordingTk()
    owner = FakeTkOwner()
    owner.tk = cast(TclInterpreter, tk_)
    lifecycle = ApplicationLifecycle(owner)

    lifecycle.close()

    assert ("after", "cancel", "after-7") in tk_.calls
    assert owner.cancelled == []


def test_stale_generation_callback_is_not_applied() -> None:
    owner = FakeTkOwner()
    lifecycle = ApplicationLifecycle(owner)
    token = lifecycle.token("document")
    called: list[str] = []

    lifecycle.after(owner, 0, lambda: called.append("old"), token=token)
    lifecycle.invalidate("document")
    callback = next(iter(owner.callbacks.values()))
    callback()

    assert called == []


def test_close_cancels_after_jobs_closes_resources_and_executor() -> None:
    owner = FakeTkOwner()
    executor = FakeExecutor()
    lifecycle = ApplicationLifecycle(owner, executor_factory=lambda: executor)
    closed: list[str] = []
    lifecycle.add_resource(lambda: closed.append("resource"))
    lifecycle.after(owner, 100, lambda: None)
    assert lifecycle.executor is executor

    lifecycle.close()

    assert lifecycle.accepting is False
    assert owner.callbacks == {}
    assert owner.cancelled == ["after-0"]
    assert closed == ["resource"]
    assert executor.shutdown_calls == [(False, True)]


def test_daemon_executor_close_does_not_wait_for_running_work() -> None:
    executor = DaemonThreadPoolExecutor(1, thread_name_prefix="test-daemon")
    started = threading.Event()
    release = threading.Event()
    events: list[str] = []

    def work() -> None:
        events.append("started")
        started.set()
        release.wait(timeout=2)
        events.append("finished")

    future = executor.submit(work)
    assert started.wait(timeout=1)

    executor.shutdown(wait=False, cancel_futures=True)
    events.append("shutdown")
    release.set()
    future.result(timeout=1)

    assert events == ["started", "shutdown", "finished"]
    assert all(thread.daemon for thread in executor._threads)


def test_close_rejects_new_executor_work() -> None:
    lifecycle = ApplicationLifecycle()
    lifecycle.close()

    try:
        executor = lifecycle.executor
    except RuntimeError as error:
        assert str(error) == "application is closing"
    else:
        raise AssertionError(f"closed lifecycle returned executor {executor!r}")
