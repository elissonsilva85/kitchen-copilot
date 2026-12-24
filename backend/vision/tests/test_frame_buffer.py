from __future__ import annotations

import threading
import time

from backend.vision.frame_buffer import LatestFrame
from backend.vision.tests.helpers import blank


def _put(buffer: LatestFrame, generation: int, mono_ms: int = 0) -> int | None:
    frame = buffer.put(blank(), generation=generation, mono_ms=mono_ms, wall_ms=0)
    return frame.frame_id if frame else None


def test_latest_wins_and_old_frames_are_dropped() -> None:
    buffer = LatestFrame()
    generation = buffer.begin_generation()
    ids = [_put(buffer, generation, i) for i in range(5)]
    assert ids == [1, 2, 3, 4, 5]
    frame = buffer.get_newer_than(1, timeout=0)
    assert frame is not None and frame.frame_id == 5 and frame.mono_ms == 4
    assert buffer.get_newer_than(5, timeout=0) is None


def test_reader_blocks_until_a_newer_frame_arrives() -> None:
    buffer = LatestFrame()
    generation = buffer.begin_generation()
    threading.Timer(0.05, _put, (buffer, generation)).start()
    started = time.monotonic()
    frame = buffer.get_newer_than(0, timeout=2)
    assert frame is not None and 0.03 < time.monotonic() - started < 1


def test_source_change_drops_the_frame_and_rejects_the_old_source_but_ids_keep_growing() -> None:
    buffer = LatestFrame()
    old = buffer.begin_generation()
    assert _put(buffer, old) == 1
    new = buffer.begin_generation()
    assert buffer.latest() is None
    assert _put(buffer, old) is None
    assert _put(buffer, new) == 2


def test_wait_consumed_blocks_until_processed_or_cancelled() -> None:
    buffer, cancelled = LatestFrame(), threading.Event()
    threading.Timer(0.05, buffer.mark_consumed, (3,)).start()
    assert buffer.wait_consumed(3, cancelled, timeout=2)
    cancelled.set()
    assert not buffer.wait_consumed(4, cancelled, timeout=2)
