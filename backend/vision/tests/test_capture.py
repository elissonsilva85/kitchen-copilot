from __future__ import annotations

import itertools
import time
from collections.abc import Iterator

import pytest

from backend.shared.types import SourceSpec
from backend.vision.capture import CaptureWorker
from backend.vision.frame_buffer import Frame, LatestFrame
from backend.vision.sources.base import EndOfStream, SourceFrame, SourceOpenError, SourceReadError
from backend.vision.tests.helpers import ScriptedSource, SystemClock, blank, raw, wait_until

FRAME = SourceFrame(blank(64, 48))


class Rig:
    def __init__(self) -> None:
        self.buffer = LatestFrame()
        self.frames: list[Frame] = []
        self.workers: list[CaptureWorker] = []

    def run(self, source: ScriptedSource, **spec: object) -> CaptureWorker:
        worker = CaptureWorker(
            source,
            SourceSpec(mode="test", **spec),  # type: ignore[arg-type]
            generation=self.buffer.begin_generation(),
            buffer=self.buffer,
            clock=SystemClock(),
            on_frame=self.frames.append,
            backoff_min_s=0.02,
            backoff_max_s=0.08,
        )
        self.workers.append(worker)
        worker.start()
        return worker


@pytest.fixture
def rig() -> Iterator[Rig]:
    rig = Rig()
    yield rig
    for worker in rig.workers:
        worker.request_stop()
        worker.join(2)
        assert not worker.is_alive()


def test_a_lost_camera_is_reopened_and_recovers(rig: Rig) -> None:
    gone, down = SourceReadError("gone"), SourceOpenError("still down")
    source = ScriptedSource([FRAME, FRAME, gone], [FRAME], open_errors=[None, down, down, None])
    states: list[str] = []
    worker = rig.run(source)

    def recovered() -> bool:
        state = worker.snapshot().state
        if not states or states[-1] != state:
            states.append(state)
        return len(rig.frames) == 3 and state == "live"

    wait_until(recovered)
    assert "no_signal" in states and "error" not in states  # it was live before, so it's not an error
    assert source.opened == 4 and source.closed == 3
    assert worker.snapshot().error is None
    assert [f.frame_id for f in rig.frames] == [1, 2, 3]


def test_a_camera_that_never_opened_is_an_error_and_keeps_retrying(rig: Rig) -> None:
    source = ScriptedSource([FRAME], open_errors=[SourceOpenError("no route")] * 3)
    worker = rig.run(source)
    wait_until(lambda: worker.snapshot().state == "error")
    assert worker.snapshot().error == "no route"
    wait_until(lambda: worker.snapshot().state == "live")


def test_backoff_grows_and_is_capped(rig: Rig) -> None:
    times: list[float] = []

    class Down(ScriptedSource):
        def open(self) -> None:
            times.append(time.monotonic())
            raise SourceOpenError("down")

    rig.run(Down())
    wait_until(lambda: len(times) >= 6)
    gaps = [b - a for a, b in itertools.pairwise(times)]
    assert gaps[0] < 0.04 and all(0.075 < g < 0.2 for g in gaps[2:5])


def test_a_permanent_failure_stops_retrying(rig: Rig) -> None:
    worker = rig.run(ScriptedSource(open_errors=[SourceOpenError("corrupt file", retriable=False)]))
    worker.join(2)
    assert not worker.is_alive()
    assert (worker.snapshot().state, worker.snapshot().error) == ("error", "corrupt file")


def test_end_of_file_goes_idle(rig: Rig) -> None:
    source = ScriptedSource([FRAME, EndOfStream()])
    worker = rig.run(source)
    worker.join(2)
    snapshot = worker.snapshot()
    assert (snapshot.state, snapshot.error, source.closed) == ("idle", None, 1)


def test_silence_becomes_no_signal_and_a_new_frame_ends_it(rig: Rig) -> None:
    source = ScriptedSource([FRAME, *[None] * 25, FRAME, *[None] * 10_000])
    source.stall_timeout_s = 0.1
    worker = rig.run(source)
    wait_until(lambda: worker.snapshot().state == "live")
    wait_until(lambda: worker.snapshot().state == "no_signal")
    assert worker.snapshot().error == source.stall_message
    wait_until(lambda: worker.snapshot().state == "live")
    assert source.opened == 1  # nothing to reconnect: the browser comes back by itself


def test_a_source_that_never_delivers_becomes_no_signal(rig: Rig) -> None:
    source = ScriptedSource()
    source.stall_timeout_s = 0.1
    worker = rig.run(source)
    assert worker.snapshot().state == "connecting"
    wait_until(lambda: worker.snapshot().state == "no_signal")


def test_an_unexpected_crash_does_not_kill_the_thread(rig: Rig) -> None:
    worker = rig.run(ScriptedSource([ValueError("driver bug")], [FRAME]))
    wait_until(lambda: worker.snapshot().state == "live")


def test_orientation_applies_to_pixels_and_truth(rig: Rig) -> None:
    truth = (raw(0.1, 0.2, 0.3, 0.15),)
    worker = rig.run(ScriptedSource([SourceFrame(blank(64, 48), truth=truth)]), rotation=90)
    wait_until(lambda: rig.frames)
    frame = rig.frames[0]
    assert (frame.width, frame.height) == (48, 64)
    assert frame.truth[0].bbox.xyxy == pytest.approx((0.65, 0.1, 0.8, 0.4))
    wait_until(lambda: worker.snapshot().width == 48)


def test_lossless_sources_wait_for_each_frame_to_be_processed(rig: Rig) -> None:
    source = ScriptedSource([FRAME] * 5)
    source.lossless = True
    source.stall_timeout_s = 0.01
    worker = rig.run(source)
    wait_until(lambda: len(rig.frames) == 1)
    time.sleep(0.05)
    assert len(rig.frames) == 1 and worker.snapshot().state == "live"
    for i in range(1, 6):
        rig.buffer.mark_consumed(i)
        wait_until(lambda i=i: len(rig.frames) == min(5, i + 1))  # type: ignore[misc]


def test_frames_of_a_replaced_source_are_ignored(rig: Rig) -> None:
    old = rig.run(ScriptedSource([*[None] * 10, FRAME]))
    rig.buffer.begin_generation()
    old.join(0.3)
    assert rig.frames == [] and rig.buffer.latest() is None
