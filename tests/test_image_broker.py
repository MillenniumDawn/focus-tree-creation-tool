from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, cast

import pytest

from hoi4cm.core.logger import get_logger
from hoi4cm.mod.graphics_catalog import AssetRef, FileStamp
from hoi4cm.ui.image_broker import ImageBroker, ImageTransform, decode_image


class _RecordHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _asset(*, generation: int = 1, stamp: int = 1) -> AssetRef:
    return AssetRef("mod", "gfx/icon.png", FileStamp(stamp, stamp, stamp), generation)


def _drain_when_ready(broker: ImageBroker) -> None:
    deadline = time.monotonic() + 2
    while broker.pending and time.monotonic() < deadline:
        broker.drain()
        time.sleep(0.001)
    broker.drain()
    assert not broker.pending


def test_decode_image_falls_back_from_invalid_dds_to_png(tmp_path) -> None:
    image = pytest.importorskip("PIL.Image")
    dds = tmp_path / "icon.dds"
    png = tmp_path / "icon.png"
    dds.write_bytes(b"not a DDS image")
    image.new("RGB", (8, 4), "#123456").save(png)

    decoded = decode_image(str(dds), ImageTransform(size=(5, 3), mode="RGBA"))

    decoded_image = cast(Any, decoded)
    assert decoded_image.mode == "RGBA"
    assert decoded_image.size == (5, 3)


def test_decode_image_finds_the_file_in_another_format_than_its_sprite(
    tmp_path,
) -> None:
    image = pytest.importorskip("PIL.Image")
    image.new("RGB", (8, 4), "#123456").save(tmp_path / "icon.tga")

    decoded = decode_image(str(tmp_path / "icon.png"), ImageTransform(size=(5, 3)))

    assert cast(Any, decoded).size == (5, 3)


def test_inflight_requests_are_deduplicated_by_stamp_and_transform() -> None:
    calls = []
    gate = threading.Event()

    def decode(path: str, transform: ImageTransform) -> object:
        calls.append((path, transform))
        gate.wait(timeout=2)
        return object()

    with ThreadPoolExecutor(max_workers=2) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: 1,
            decoder=decode,
            realizer=lambda image: image,
            pillow_available=True,
        )
        results: list[object] = []
        broker.request(_asset(), "/tmp/icon.png", owner="a", callback=results.append)
        broker.request(_asset(), "/tmp/icon.png", owner="b", callback=results.append)
        gate.set()
        _drain_when_ready(broker)

    assert len(calls) == 1
    assert len(results) == 2


def test_changed_stamp_or_transform_starts_distinct_work() -> None:
    calls = []

    def decode(path: str, transform: ImageTransform) -> object:
        calls.append((path, transform))
        return object()

    with ThreadPoolExecutor(max_workers=2) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: 1,
            decoder=decode,
            realizer=lambda image: image,
            pillow_available=True,
        )
        broker.request(
            _asset(stamp=1), "/tmp/icon.png", owner=1, callback=lambda _: None
        )
        broker.request(
            _asset(stamp=2), "/tmp/icon.png", owner=2, callback=lambda _: None
        )
        broker.request(
            _asset(stamp=1),
            "/tmp/icon.png",
            transform=ImageTransform((32, 32)),
            owner=3,
            callback=lambda _: None,
        )
        _drain_when_ready(broker)

    assert len(calls) == 3


def test_stale_generation_is_not_realized_or_delivered() -> None:
    generation = 1
    gate = threading.Event()
    realized: list[object] = []
    delivered: list[object] = []

    def decode(path: str, transform: ImageTransform) -> object:
        gate.wait(timeout=2)
        return object()

    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: generation,
            decoder=decode,
            realizer=lambda image: realized.append(image),
            pillow_available=True,
        )
        broker.request(_asset(), "/tmp/icon.png", owner=1, callback=delivered.append)
        generation = 2
        gate.set()
        _drain_when_ready(broker)

    assert realized == []
    assert delivered == []


def test_new_generation_does_not_reuse_stale_inflight_decode() -> None:
    generation = 1
    gate = threading.Event()
    decode_count = 0
    old_results: list[object] = []
    new_results: list[object] = []

    def decode(path: str, transform: ImageTransform) -> object:
        nonlocal decode_count
        decode_count += 1
        gate.wait(timeout=2)
        return object()

    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: generation,
            decoder=decode,
            realizer=lambda image: image,
            pillow_available=True,
        )
        broker.request(
            _asset(generation=1),
            "/tmp/icon.png",
            owner="old",
            callback=old_results.append,
        )
        generation = 2
        broker.request(
            _asset(generation=2),
            "/tmp/icon.png",
            owner="new",
            callback=new_results.append,
        )
        gate.set()
        _drain_when_ready(broker)

    assert decode_count == 2
    assert old_results == []
    assert len(new_results) == 1


def test_cache_hit_survives_generation_change() -> None:
    generation = 1
    decode_count = 0

    def decode(path: str, transform: ImageTransform) -> object:
        nonlocal decode_count
        decode_count += 1
        return object()

    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: generation,
            decoder=decode,
            realizer=lambda image: image,
            pillow_available=True,
        )
        broker.request(
            _asset(generation=1), "/tmp/icon.png", owner="a", callback=lambda _: None
        )
        _drain_when_ready(broker)
        generation = 2
        result = broker.request(
            _asset(generation=2), "/tmp/icon.png", owner="b", callback=lambda _: None
        )

    assert decode_count == 1
    assert result is not None


def test_zero_stamp_cache_misses_after_generation_change() -> None:
    generation = 1
    decode_count = 0

    def decode(path: str, transform: ImageTransform) -> object:
        nonlocal decode_count
        decode_count += 1
        return object()

    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: generation,
            decoder=decode,
            realizer=lambda image: image,
            pillow_available=True,
        )
        broker.request(
            _asset(generation=1, stamp=0),
            "/tmp/icon.png",
            owner="old",
            callback=lambda _: None,
        )
        _drain_when_ready(broker)
        generation = 2
        broker.request(
            _asset(generation=2, stamp=0),
            "/tmp/icon.png",
            owner="new",
            callback=lambda _: None,
        )
        _drain_when_ready(broker)

    assert decode_count == 2


def test_release_cancels_queued_decode() -> None:
    logger = get_logger("image_broker")
    handler = _RecordHandler()
    logger.addHandler(handler)
    started = threading.Event()
    unblock = threading.Event()
    calls = []

    def decode(path: str, transform: ImageTransform) -> object:
        calls.append(path)
        if path.endswith("first.png"):
            started.set()
            unblock.wait(timeout=2)
        return object()

    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            broker = ImageBroker(
                executor,
                generation=lambda: 1,
                decoder=decode,
                realizer=lambda image: image,
                pillow_available=True,
            )
            broker.request(
                _asset(), "/tmp/first.png", owner="first", callback=lambda _: None
            )
            assert started.wait(timeout=2)
            broker.request(
                _asset(stamp=2),
                "/tmp/second.png",
                owner="second",
                callback=lambda _: None,
            )
            broker.release("second")
            unblock.set()
            _drain_when_ready(broker)

        assert calls == ["/tmp/first.png"]
        assert not handler.records
    finally:
        logger.removeHandler(handler)


def test_failed_decode_delivers_none_to_subscribers() -> None:
    delivered: list[object] = []

    def decode(path: str, transform: ImageTransform) -> object:
        raise OSError("boom")

    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: 1,
            decoder=decode,
            realizer=lambda image: image,
            pillow_available=True,
        )
        broker.request(_asset(), "/tmp/icon.png", owner="a", callback=delivered.append)
        _drain_when_ready(broker)

        # A later request for the same failed asset is served from the cache
        # and still delivers None rather than hanging on a placeholder.
        cached: list[object] = []
        broker.request(_asset(), "/tmp/icon.png", owner="b", callback=cached.append)
        broker.drain()

    assert delivered == [None]
    assert cached == [None]


class _UnexpectedDecodeError(Exception):
    pass


@pytest.mark.parametrize("kind", ["custom", "decompression_bomb"])
def test_unexpected_decode_error_delivers_failure_and_retires_request(
    kind: str,
) -> None:
    error: Exception = _UnexpectedDecodeError("boom")
    if kind == "decompression_bomb":
        error = pytest.importorskip("PIL.Image").DecompressionBombError("too big")
    delivered: dict[str, list[object]] = {"a": [], "b": [], "other": []}

    def decode(path: str, transform: ImageTransform) -> object:
        if path.endswith("bad.png"):
            raise error
        return path

    logger = get_logger("image_broker")
    handler = _RecordHandler()
    logger.addHandler(handler)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            broker = ImageBroker(
                executor,
                generation=lambda: 1,
                decoder=decode,
                realizer=lambda image: image,
                pillow_available=True,
            )
            for owner in ("a", "b"):
                broker.request(
                    _asset(),
                    "/tmp/bad.png",
                    owner=owner,
                    callback=delivered[owner].append,
                )
            broker.request(
                _asset(),
                "/tmp/good.png",
                owner="other",
                callback=delivered["other"].append,
            )
            _drain_when_ready(broker)
    finally:
        logger.removeHandler(handler)

    assert delivered["a"] == [None]
    assert delivered["b"] == [None]
    assert delivered["other"] == [os.path.normcase(os.path.abspath("/tmp/good.png"))]
    assert not broker.pending
    assert len(handler.records) == 1


def test_decode_runs_on_worker_and_realization_runs_on_owner_thread() -> None:
    owner_thread = threading.get_ident()
    decode_threads = []
    realize_threads = []

    def decode(path: str, transform: ImageTransform) -> object:
        decode_threads.append(threading.get_ident())
        return object()

    def realize(image: object) -> object:
        realize_threads.append(threading.get_ident())
        return image

    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: 1,
            decoder=decode,
            realizer=realize,
            pillow_available=True,
        )
        broker.request(_asset(), "/tmp/icon.png", owner=1, callback=lambda _: None)
        _drain_when_ready(broker)

    assert decode_threads
    assert all(thread != owner_thread for thread in decode_threads)
    assert realize_threads == [owner_thread]


def test_drain_rejects_non_owner_thread() -> None:
    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(executor, generation=lambda: 1)
        future = executor.submit(broker.drain)
        with pytest.raises(RuntimeError, match="owner thread"):
            future.result(timeout=2)


def test_cache_and_pins_are_bounded() -> None:
    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: 1,
            decoder=lambda path, transform: object(),
            realizer=lambda image: image,
            pillow_available=True,
            cache_size=2,
            pin_size=1,
        )
        for index in range(3):
            broker.request(
                _asset(stamp=index),
                f"/tmp/{index}.png",
                owner=index,
                callback=lambda _: None,
            )
        _drain_when_ready(broker)

    assert broker.cache_count == 2
    assert broker.pin_count == 1


def test_missing_pillow_does_not_submit_or_realize() -> None:
    decoded = []
    realized = []
    delivered: list[object] = []
    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: 1,
            decoder=lambda path, transform: decoded.append(path),
            realizer=lambda image: realized.append(image),
            pillow_available=False,
        )
        result = broker.request(
            _asset(), "/tmp/icon.png", owner=1, callback=delivered.append
        )
        _drain_when_ready(broker)

    assert result is None
    assert decoded == []
    assert realized == []
    assert delivered == [None]


def test_generation_drop_reports_only_still_interested_owners() -> None:
    """A stale completion notifies the host, released/replaced owners do not."""
    gate = threading.Event()
    generation = 1
    dropped: list[object] = []
    delivered_a: list[object] = []
    delivered_c: list[object] = []

    def decode(path: str, transform: ImageTransform) -> object:
        gate.wait(timeout=2)
        return object()

    with ThreadPoolExecutor(max_workers=3) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: generation,
            decoder=decode,
            realizer=lambda image: image,
            pillow_available=True,
            on_dropped=dropped.extend,
        )
        broker.request(
            _asset(), "/tmp/first.png", owner="a", callback=delivered_a.append
        )
        broker.request(_asset(), "/tmp/second.png", owner="b", callback=lambda _: None)
        broker.request(
            _asset(), "/tmp/third.png", owner="c", callback=delivered_c.append
        )
        broker.release("b")
        generation = 2
        broker.request(
            _asset(generation=2),
            "/tmp/fourth.png",
            owner="c",
            callback=delivered_c.append,
        )
        gate.set()
        _drain_when_ready(broker)

        # The retry: the reported owner re-requests under the new generation.
        retry: list[object] = []
        broker.request(
            _asset(generation=2), "/tmp/first.png", owner="a", callback=retry.append
        )
        _drain_when_ready(broker)

    assert dropped == ["a"]
    assert delivered_a == []
    # c's delivery is its fourth.png replacement; the dropped third.png decode
    # is never delivered and b was released, so neither is reported for retry.
    assert delivered_c != []
    assert retry != []


def test_stable_generation_delivery_does_not_report_drops() -> None:
    dropped: list[object] = []
    delivered: list[object] = []

    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: 1,
            decoder=lambda path, transform: object(),
            realizer=lambda image: image,
            pillow_available=True,
            on_dropped=dropped.extend,
        )
        broker.request(_asset(), "/tmp/icon.png", owner="a", callback=delivered.append)
        _drain_when_ready(broker)

    assert delivered != []
    assert dropped == []


def test_generation_change_during_realization_reports_dropped_owner() -> None:
    generation = 1
    dropped: list[object] = []
    delivered: list[object] = []

    def realize(image: object) -> object:
        nonlocal generation
        generation = 2
        return image

    with ThreadPoolExecutor(max_workers=1) as executor:
        broker = ImageBroker(
            executor,
            generation=lambda: generation,
            decoder=lambda path, transform: object(),
            realizer=realize,
            pillow_available=True,
            on_dropped=dropped.extend,
        )
        broker.request(_asset(), "/tmp/icon.png", owner="a", callback=delivered.append)
        _drain_when_ready(broker)

        assert dropped == ["a"]
        assert delivered == []
        assert broker.cache_count == 0
        assert broker.pin_count == 0

        broker.request(
            _asset(generation=2),
            "/tmp/icon.png",
            owner="a",
            callback=delivered.append,
        )
        _drain_when_ready(broker)

    assert len(delivered) == 1
    assert dropped == ["a"]


def test_close_drops_inflight_owner_callback_without_waiting() -> None:
    gate = threading.Event()
    started = threading.Event()
    delivered: list[object] = []
    events: list[str] = []

    def decode(path: str, transform: ImageTransform) -> object:
        events.append("started")
        started.set()
        gate.wait(timeout=2)
        events.append("finished")
        return object()

    executor = ThreadPoolExecutor(max_workers=1)
    broker = ImageBroker(
        executor,
        generation=lambda: 1,
        decoder=decode,
        realizer=lambda image: image,
        pillow_available=True,
    )
    broker.request(_asset(), "/tmp/icon.png", owner="window", callback=delivered.append)
    assert started.wait(timeout=2)

    broker.close()
    events.append("closed")
    gate.set()
    executor.shutdown(wait=True)
    broker.drain()

    assert events == ["started", "closed", "finished"]
    assert delivered == []
    assert not broker.pending
