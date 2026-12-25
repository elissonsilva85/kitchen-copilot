"""End to end with fake detectors: threads, event loop, status, switching."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Any

import cv2
import pytest

from backend.shared.protocols import VisionPipeline
from backend.shared.schemas import BBox as WireBBox
from backend.shared.schemas import DetectionSettings
from backend.shared.types import DetectionFrame, SourceError, SourceSpec
from backend.vision import create_pipeline
from backend.vision.detectors.base import DetectorFactory, PromptSet, RawDetection
from backend.vision.detectors.fake import OracleDetector, empty_factory, oracle_factory, scripted_factory
from backend.vision.frame_buffer import Frame
from backend.vision.pipeline import VisionPipelineImpl
from backend.vision.tests.helpers import SystemClock, blank, config, eventually, raw

TEST = SourceSpec(mode="test", width=320, height=180)
BROWSER = SourceSpec(mode="browser")


def _jpeg(value: int = 90) -> bytes:
    data: bytes = cv2.imencode(".jpg", blank(96, 54, value))[1].tobytes()
    return data


@asynccontextmanager
async def running(
    detectors: DetectorFactory = oracle_factory, spec: SourceSpec | None = TEST, **detection: object
) -> AsyncIterator[tuple[VisionPipelineImpl, list[DetectionFrame]]]:
    pipeline = VisionPipelineImpl(config(**detection), SystemClock(), detectors)
    frames: list[DetectionFrame] = []
    pipeline.subscribe(frames.append)
    await pipeline.start()
    try:
        if spec is not None:
            pipeline.select_source(spec)
        yield pipeline, frames
    finally:
        await pipeline.stop()


def test_the_factory_satisfies_the_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KC_DETECTOR", "fake-oracle")
    pipeline = create_pipeline(config(), SystemClock())
    assert isinstance(pipeline, VisionPipeline)
    status = pipeline.status()
    assert (status.camera.state, status.camera.mode, status.inference.model) == ("idle", "browser", None)
    assert pipeline.latest_jpeg() is None and not pipeline.ingest(_jpeg(), 0, 0)


async def test_detections_reach_the_loop_thread_with_stable_ids() -> None:
    loop_thread, threads = threading.get_ident(), set()
    async with running(inference_fps=20) as (pipeline, frames):
        pipeline.subscribe(lambda _: threads.add(threading.get_ident()))
        await eventually(lambda: len(frames) >= 12)
    assert threads == {loop_thread}
    assert [f.frame_id for f in frames] == sorted({f.frame_id for f in frames})
    confirmed = [f for f in frames if f.targets]
    assert len(confirmed) >= 9 and all({t.track_id for t in f.targets} == {1, 2, 3} for f in confirmed)
    last = frames[-1]
    assert (last.width, last.height) == (320, 180) and not last.quality.degraded
    assert all(t.appearance is not None and t.role == "target" for t in last.targets)
    assert abs(last.captured_wall_ms - time.time() * 1000) < 2000
    for det in last.targets:  # valid on the wire as they are
        WireBBox(x=det.bbox.x, y=det.bbox.y, w=det.bbox.w, h=det.bbox.h)


async def test_occluders_are_reported_untracked() -> None:
    script = scripted_factory([[raw(0.4, 0.4), raw(0.38, 0.38, 0.2, 0.2, label="hand", role="occluder")]])
    async with running(script, inference_fps=20) as (_, frames):
        await eventually(lambda: frames and frames[-1].targets)
    (hand,) = frames[-1].occluders
    assert (hand.label, hand.track_id, hand.appearance) == ("hand", None, None)


async def test_inference_rate_is_throttled() -> None:
    async with running(inference_fps=8) as (pipeline, frames):
        await eventually(lambda: frames)
        count, started = len(frames), time.monotonic()
        await asyncio.sleep(2)
        rate = (len(frames) - count) / (time.monotonic() - started)
        assert rate == pytest.approx(8, rel=0.2)
        status = pipeline.status()
    assert status.inference.fps == pytest.approx(8, rel=0.25)
    assert status.camera.state == "live" and status.camera.fps == pytest.approx(30, rel=0.25)


async def test_status_fits_the_contract_and_describes_the_run() -> None:
    async with running(inference_fps=20) as (pipeline, frames):
        await eventually(lambda: len(frames) > 3)
        client = asyncio.create_task(_consume(pipeline.next_jpeg, 10))
        await asyncio.wait_for(client, 3)
        status = pipeline.status()
    assert status.camera.source_label == "Test pattern" and status.camera.error is None
    assert (status.camera.width, status.camera.height) == (320, 180)
    assert status.inference.model == "fake-oracle" and status.inference.latency_ms_p95 > 0
    assert status.stream.clients == 1 and status.stream.fps > 5


def _has(items: list[Any], count: int) -> bool:
    return len(items) >= count


async def _consume(next_jpeg: Callable[[int], Coroutine[Any, Any, tuple[int, bytes]]], count: int) -> None:
    last = 0
    for _ in range(count):
        frame_id, jpeg = await next_jpeg(last)
        assert frame_id > last and jpeg[:2] == b"\xff\xd8"
        last = frame_id


# ---------------------------------------------------------------------- browser mode (primary)


async def test_browser_frames_go_from_ingest_to_detections() -> None:
    script = scripted_factory([[raw(0.4, 0.4)]])
    async with running(script, BROWSER, inference_fps=20) as (pipeline, frames):
        assert pipeline.status().camera.state == "connecting"
        for seq in range(8):
            assert pipeline.ingest(_jpeg(80 + seq), client_ts=0, seq=seq)  # a wrong client clock is fine
            await eventually(partial(_has, frames, seq + 1))
        status = pipeline.status()
        latest = pipeline.latest_jpeg()
    assert status.camera.state == "live" and (status.camera.width, status.camera.height) == (96, 54)
    assert frames[-1].targets[0].track_id == 1
    assert latest is not None and latest[0] == frames[-1].frame_id


async def test_every_browser_frame_at_the_agreed_rate_is_processed() -> None:
    """The client is already paced to inference_fps; a second throttle must not drop its frames."""
    async with running(empty_factory, BROWSER, inference_fps=10) as (pipeline, frames):
        await eventually(lambda: pipeline.status().inference.model)
        for seq in range(15):
            pipeline.ingest(_jpeg(), 0, seq)
            await asyncio.sleep(0.095 if seq % 2 else 0.105)
        await asyncio.sleep(0.1)
    assert len(frames) == 15


async def test_a_flooding_client_does_not_exceed_twice_the_rate_or_block_the_loop() -> None:
    async with running(empty_factory, BROWSER, inference_fps=10) as (pipeline, frames):
        await eventually(lambda: pipeline.status().inference.model)
        jpeg, worst, started = _jpeg(), 0.0, time.monotonic()
        while time.monotonic() - started < 0.6:
            before = time.perf_counter()
            pipeline.ingest(jpeg, 0, 0)
            worst = max(worst, time.perf_counter() - before)
            await asyncio.sleep(0.002)
    assert 5 <= len(frames) <= 14
    assert worst < 0.05


async def test_bad_browser_frames_are_refused_and_do_no_harm() -> None:
    async with running(empty_factory, BROWSER, inference_fps=20) as (pipeline, frames):
        assert not pipeline.ingest(b"", 0, 0)
        assert not pipeline.ingest(b"not a jpeg", 0, 1)
        assert not pipeline.ingest(_jpeg()[:-20], 0, 2)
        assert pipeline.ingest(_jpeg(), 0, 3)
        await eventually(lambda: len(frames) == 1)


async def test_a_hidden_tab_becomes_no_signal_within_about_two_seconds() -> None:
    async with running(empty_factory, BROWSER) as (pipeline, _):
        pipeline.ingest(_jpeg(), 0, 0)
        await eventually(lambda: pipeline.status().camera.state == "live")
        started = time.monotonic()
        await eventually(lambda: pipeline.status().camera.state == "no_signal")
        assert 1.5 < time.monotonic() - started < 2.6
        assert "tab" in (pipeline.status().camera.error or "")
        pipeline.ingest(_jpeg(), 0, 1)
        await eventually(lambda: pipeline.status().camera.state == "live")


async def test_ingest_is_refused_in_other_modes() -> None:
    async with running() as (pipeline, _):
        assert not pipeline.ingest(_jpeg(), 0, 0)


# ---------------------------------------------------------------------- switching and lifecycle


async def test_switching_sources() -> None:
    async with running(inference_fps=20) as (pipeline, frames):
        await eventually(lambda: any(f.targets for f in frames))
        last_id = frames[-1].frame_id
        pipeline.select_source(SourceSpec(mode="test", width=160, height=120, rotation=90))
        frames.clear()
        assert pipeline.latest_jpeg() is None
        await eventually(lambda: any(f.targets for f in frames))
    assert all((f.width, f.height) == (120, 160) and f.frame_id > last_id for f in frames)
    ids = {t.track_id for f in frames for t in f.targets}
    assert ids.isdisjoint({1, 2, 3})  # a new scene never inherits old track IDs


async def test_an_invalid_source_leaves_the_current_one_running() -> None:
    async with running(inference_fps=20) as (pipeline, frames):
        await eventually(lambda: frames)
        with pytest.raises(SourceError):
            pipeline.select_source(SourceSpec(mode="url", url="ftp://x"))
        count = len(frames)
        await eventually(lambda: len(frames) > count + 2)
        assert pipeline.status().camera.mode == "test"


async def test_a_source_that_cannot_open_reports_an_error_without_blocking() -> None:
    async with running(empty_factory, None) as (pipeline, _):
        started = time.monotonic()
        pipeline.select_source(SourceSpec(mode="url", url="http://u:secret@127.0.0.1:9/v"))
        assert time.monotonic() - started < 0.1
        await eventually(lambda: pipeline.status().camera.state == "error")
        camera = pipeline.status().camera
        assert camera.error == "Could not open http://***@127.0.0.1:9/v"
        assert camera.source_label == "http://***@127.0.0.1:9/v"


async def test_select_before_start_stop_and_restart() -> None:
    pipeline = VisionPipelineImpl(config(inference_fps=20), SystemClock(), oracle_factory)
    frames: list[DetectionFrame] = []
    unsubscribe = pipeline.subscribe(frames.append)
    pipeline.select_source(TEST)
    for _ in range(2):
        frames.clear()
        await pipeline.start()
        await eventually(lambda: frames)
        waiting = asyncio.create_task(pipeline.next_jpeg(10**9))
        await asyncio.sleep(0.01)
        started = time.monotonic()
        await pipeline.stop()
        assert time.monotonic() - started < 2
        with pytest.raises(SourceError):
            await waiting
        assert not [t for t in threading.enumerate() if t.name.startswith("kc-")]
        frames.clear()
        await asyncio.sleep(0.1)
        assert not frames and pipeline.status().camera.state == "idle"
    unsubscribe()
    unsubscribe()  # harmless twice


async def test_unsubscribed_and_broken_callbacks_do_not_affect_others() -> None:
    def broken(_: DetectionFrame) -> None:
        raise ValueError("subscriber bug")

    async with running(inference_fps=20) as (pipeline, frames):
        pipeline.subscribe(broken)
        other: list[DetectionFrame] = []
        unsubscribe = pipeline.subscribe(other.append)
        await eventually(lambda: other)
        unsubscribe()
        seen, count = len(other), len(frames)
        await eventually(lambda: len(frames) > count + 3)
        assert len(other) == seen


async def test_lossless_file_replay_processes_every_frame(tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), 10, (160, 96))
    for i in range(25):
        writer.write(blank(160, 96, 40 + i * 5))
    writer.release()

    def slow(_: Frame) -> list[RawDetection]:
        time.sleep(0.01)
        return [raw(0.4, 0.4)]

    spec = SourceSpec(mode="file", path=str(path), loop=False, realtime=False)
    async with running(scripted_factory(slow), spec) as (pipeline, frames):
        await eventually(lambda: pipeline.status().camera.state == "idle")
        await eventually(lambda: len(frames) == 25)
    assert frames[-1].targets[0].track_id == 1


# ---------------------------------------------------------------------- detector problems


async def test_a_failing_detector_is_reported_and_recovers() -> None:
    failing = [True]

    def detect(_: Frame) -> list[RawDetection]:
        if failing[0]:
            raise RuntimeError("bad tensor")
        return []

    async with running(scripted_factory(detect), inference_fps=30) as (pipeline, frames):
        await eventually(lambda: pipeline.status().inference.error)
        status = pipeline.status()
        assert "bad tensor" in (status.inference.error or "")
        assert status.camera.state == "live" and status.camera.error is None  # the camera is fine
        failing[0] = False
        await eventually(lambda: frames, within=5)
        assert pipeline.status().inference.error is None


async def test_configure_applies_thresholds_and_prompts_live() -> None:
    async with running(inference_fps=20) as (pipeline, frames):
        await eventually(lambda: frames and frames[-1].targets)
        pipeline.configure(config(inference_fps=20, target_prompts=["tofu"]))
        await eventually(lambda: {t.label for t in frames[-1].targets} == {"tofu"})
        assert {t.track_id for t in frames[-1].targets} == {1, 2, 3}  # a prompt change keeps the tracks
        pipeline.configure(config(inference_fps=20, target_prompts=["tofu"], max_area=0.003, min_area=0.002))
        await eventually(lambda: not frames[-1].targets)


async def test_blank_prompts_keep_the_last_good_detector() -> None:
    built: list[PromptSet] = []

    def factory(prompts: PromptSet) -> OracleDetector:
        built.append(prompts)
        return OracleDetector(prompts)

    async with running(factory, inference_fps=20) as (pipeline, frames):
        await eventually(lambda: frames and frames[-1].targets)
        pipeline.configure(config(inference_fps=20, target_prompts=[" "]))
        assert "target prompt" in (pipeline.status().inference.error or "")
        count = len(frames)
        await eventually(lambda: len(frames) > count + 2)
        assert frames[-1].targets and len(built) == 1
        pipeline.configure(config(inference_fps=20))
        assert pipeline.status().inference.error is None


def test_default_settings_are_what_the_contract_says() -> None:
    d = DetectionSettings()
    assert (d.conf_new, d.conf_keep, d.inference_fps, d.imgsz) == (0.05, 0.05, 4, 640)
