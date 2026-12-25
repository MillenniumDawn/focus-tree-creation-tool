"""Thread pool whose threads never keep the app from closing.

The standard ``ThreadPoolExecutor`` waits for running work at exit. These
threads are daemons, so a long scan is abandoned instead.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from concurrent.futures import Executor, Future
from dataclasses import dataclass
from typing import Any, ParamSpec, TypeVar

_P = ParamSpec("_P")
_T = TypeVar("_T")


@dataclass(frozen=True)
class _WorkItem:
    future: Future[Any]
    work: Callable[[], object]


class DaemonThreadPoolExecutor(Executor):
    def __init__(self, max_workers: int = 2, *, thread_name_prefix: str) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be positive")
        self._max_workers = max_workers
        self._thread_name_prefix = thread_name_prefix
        self._queue: queue.Queue[_WorkItem | None] = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._shutdown = False

    def submit(
        self, fn: Callable[_P, _T], /, *args: _P.args, **kwargs: _P.kwargs
    ) -> Future[_T]:
        with self._lock:
            if self._shutdown:
                raise RuntimeError("cannot schedule new futures after shutdown")
            self._start_workers_locked()
            future: Future[_T] = Future()
            self._queue.put(_WorkItem(future, lambda: fn(*args, **kwargs)))
            return future

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        with self._lock:
            if not self._shutdown:
                self._shutdown = True
                if cancel_futures:
                    self._cancel_pending_locked()
                for _ in self._threads:
                    self._queue.put(None)
            threads = tuple(self._threads)
        if wait:
            for thread in threads:
                thread.join()

    def _start_workers_locked(self) -> None:
        if self._threads:
            return
        for index in range(self._max_workers):
            thread = threading.Thread(
                target=self._worker,
                name=f"{self._thread_name_prefix}_{index}",
                daemon=True,
            )
            thread.start()
            self._threads.append(thread)

    def _cancel_pending_locked(self) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return
            if item is not None:
                item.future.cancel()

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            self._run_item(item)
            del item  # release the finished job before blocking on the next get()

    def _run_item(self, item: _WorkItem) -> None:
        future = item.future
        work = item.work
        # A failure traceback keeps this frame alive, so drop the item here
        # instead of relying on the frame's teardown.
        del item
        if not future.set_running_or_notify_cancel():
            return
        try:
            result = work()
        # intentional: propagate BaseException to future (incl. KeyboardInterrupt)
        except BaseException as error:
            future.set_exception(error)
            del future  # the stored traceback pins this frame; avoid a cycle
        else:
            future.set_result(result)


__all__ = ["DaemonThreadPoolExecutor"]
