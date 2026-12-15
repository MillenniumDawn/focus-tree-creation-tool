"""Tests for hoi4cm.core.concurrency.DaemonThreadPoolExecutor.

Headless, no Tk: the executor is pure threading + queue. Tests wait on the
returned Future instead of sleeping, and always shut the executor down so
daemon threads don't leak across tests. The idle-release tests swap in a queue
that signals every worker get() call, so they can check what the worker still
holds once it is back waiting for work.
"""

import gc
import queue
import threading
import time
import weakref
from typing import Any

import pytest

from hoi4cm.core.concurrency import DaemonThreadPoolExecutor


class _Payload:
    """Weakref-able stand-in for a job's argument or result."""


class _Boom(BaseException):
    """BaseException subclass: the future must carry it like any other failure."""


class _SignalingQueue(queue.Queue[Any]):
    """queue.Queue that reports each get() call made by a worker."""

    def __init__(self) -> None:
        super().__init__()
        self._get_calls = 0
        self._entered = threading.Condition()

    def get(self, block: bool = True, timeout: float | None = None) -> Any:
        with self._entered:
            self._get_calls += 1
            self._entered.notify_all()
        return super().get(block, timeout)

    def wait_for_get_calls(self, count: int, *, timeout: float = 5.0) -> bool:
        """Block until workers have started at least count get() calls."""
        with self._entered:
            return self._entered.wait_for(
                lambda: self._get_calls >= count, timeout=timeout
            )


def _executor_with_idle_signal() -> tuple[DaemonThreadPoolExecutor, _SignalingQueue]:
    """Build a one-worker executor whose queue reports its get() calls."""
    ex = DaemonThreadPoolExecutor(max_workers=1, thread_name_prefix="t")
    signals = _SignalingQueue()
    ex._queue = signals
    return ex, signals


def test_submit_runs_work_and_returns_result():
    with DaemonThreadPoolExecutor(max_workers=2, thread_name_prefix="t") as ex:
        future = ex.submit(lambda: 1 + 1)
        assert future.result(timeout=5) == 2


def test_submit_passes_args_and_kwargs():
    with DaemonThreadPoolExecutor(max_workers=1, thread_name_prefix="t") as ex:
        future = ex.submit(lambda a, b, c=0: a + b + c, 1, 2, c=3)
        assert future.result(timeout=5) == 6


def test_submit_work_raising_sets_future_exception():
    with DaemonThreadPoolExecutor(max_workers=1, thread_name_prefix="t") as ex:
        future = ex.submit(lambda: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            future.result(timeout=5)


def test_shutdown_waits_for_inflight_work():
    done = threading.Event()

    def work():
        time.sleep(0.01)
        done.set()
        return "ok"

    ex = DaemonThreadPoolExecutor(max_workers=1, thread_name_prefix="t")
    future = ex.submit(work)
    ex.shutdown(wait=True)
    assert done.is_set()
    assert future.result() == "ok"


def test_submit_after_shutdown_raises():
    ex = DaemonThreadPoolExecutor(max_workers=1, thread_name_prefix="t")
    ex.shutdown()
    with pytest.raises(RuntimeError):
        ex.submit(lambda: None)


def test_cancel_futures_cancels_pending():
    started = threading.Event()
    gate = threading.Event()

    def slow(x):
        if x == "first":
            started.set()
        gate.wait(timeout=5)
        return x

    ex = DaemonThreadPoolExecutor(max_workers=1, thread_name_prefix="t")
    first = ex.submit(slow, "first")
    # Wait until the single worker has dequeued `first`, so only `pending`
    # is still in the queue and gets cancelled by cancel_futures.
    assert started.wait(timeout=5)
    pending = ex.submit(slow, "pending")
    ex.shutdown(wait=False, cancel_futures=True)
    gate.set()
    assert pending.cancelled()
    assert first.result(timeout=5) == "first"


def test_worker_releases_arguments_and_result_before_next_get():
    def produce(_value):
        return _Payload()

    argument = _Payload()
    argument_ref = weakref.ref(argument)
    ex, signals = _executor_with_idle_signal()
    try:
        future = ex.submit(produce, argument)
        result = future.result(timeout=5)
        assert isinstance(result, _Payload)
        result_ref = weakref.ref(result)
        del argument, result, future
        assert signals.wait_for_get_calls(2)
        gc.collect()
        assert argument_ref() is None
        assert result_ref() is None
    finally:
        ex.shutdown()


def test_worker_releases_cancelled_item_before_next_get():
    started = threading.Event()
    gate = threading.Event()

    def hold_first():
        started.set()
        gate.wait(timeout=5)
        return "first"

    argument = _Payload()
    argument_ref = weakref.ref(argument)
    ex, signals = _executor_with_idle_signal()
    try:
        first = ex.submit(hold_first)
        # Wait until the single worker has dequeued `first`, so the cancelled
        # job is still in the queue when the worker picks it up.
        assert started.wait(timeout=5)
        pending = ex.submit(lambda value: value, argument)
        assert pending.cancel()
        del argument, pending
        gate.set()
        assert first.result(timeout=5) == "first"
        # `first`, then the cancelled job, then the idle get().
        assert signals.wait_for_get_calls(3)
        gc.collect()
        assert argument_ref() is None
    finally:
        ex.shutdown()


def test_worker_releases_failed_item_before_next_get():
    def fail(_value):
        raise _Boom("boom")

    argument = _Payload()
    argument_ref = weakref.ref(argument)
    ex, signals = _executor_with_idle_signal()
    try:
        future = ex.submit(fail, argument)
        del argument
        error = future.exception(timeout=5)
        assert isinstance(error, _Boom)
        del error, future
        assert signals.wait_for_get_calls(2)
        gc.collect()
        assert argument_ref() is None
    finally:
        ex.shutdown()


def test_threads_are_daemon():
    ex = DaemonThreadPoolExecutor(max_workers=1, thread_name_prefix="t")
    try:
        future = ex.submit(threading.current_thread)
        worker_thread = future.result(timeout=5)
        assert isinstance(worker_thread, threading.Thread)
        assert worker_thread.daemon is True
    finally:
        ex.shutdown()


def test_thread_name_prefix():
    ex = DaemonThreadPoolExecutor(max_workers=1, thread_name_prefix="hoi4cm-test")
    try:
        future = ex.submit(threading.current_thread)
        worker_thread = future.result(timeout=5)
        assert isinstance(worker_thread, threading.Thread)
        assert worker_thread.name.startswith("hoi4cm-test_")
    finally:
        ex.shutdown()


def test_multiple_workers_run_concurrently():
    import collections

    seen = collections.deque()
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def work(i):
        barrier.wait(timeout=5)
        with lock:
            seen.append(i)
        return i

    ex = DaemonThreadPoolExecutor(max_workers=2, thread_name_prefix="t")
    try:
        f1 = ex.submit(work, 1)
        f2 = ex.submit(work, 2)
        f1.result(timeout=5)
        f2.result(timeout=5)
    finally:
        ex.shutdown()
    # Both workers crossed the barrier, so they ran on separate threads.
    assert sorted(seen) == [1, 2]


def test_invalid_max_workers_raises():
    with pytest.raises(ValueError):
        DaemonThreadPoolExecutor(max_workers=0, thread_name_prefix="t")
