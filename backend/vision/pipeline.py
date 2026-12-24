"""``VisionPipelineImpl``: capture thread → latest frame → inference thread → ``DetectionFrame``s.

Threads
    * capture (one per selected source): read, orient, publish, encode JPEG if someone watches
    * inference: newest frame → detect → filter → track → measure → dispatch
    * detector loader: builds models in the background
Public methods are called on the asyncio loop thread and never block it. Subscribers run there too.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from backend.shared.protocols import Clock, VisionPipeline
from backend.shared.schemas import CameraStatus, InferenceStatus, StreamStatus
from backend.shared.types import (
    CameraInfo,
    Detection,
    DetectionFrame,
    FrameQuality,
    SourceSpec,
    VisionConfig,
    VisionStatus,
)
from backend.vision import cameras
from backend.vision.analysis.appearance import measure_appearance
from backend.vision.analysis.quality import QualityAnalyzer
from backend.vision.capture import CaptureState, CaptureWorker
from backend.vision.detectors.base import Detector, DetectorError, DetectorFactory, PromptSet, RawDetection
from backend.vision.detectors.loader import DetectorLoader
from backend.vision.detectors.registry import DEFAULT_DETECTOR, detector_factory
from backend.vision.encoder import JpegEncoder
from backend.vision.filters import FilterParams, filter_detections
from backend.vision.frame_buffer import Frame, LatestFrame
from backend.vision.metrics import FpsMeter, LatencyWindow
from backend.vision.sources.factory import create_source
from backend.vision.sources.ingest_source import IngestSource
from backend.vision.tracking import ByteTracker, TrackerParams

log = logging.getLogger(__name__)

STOP_TIMEOUT_S = 2.0
_POLL_S = 0.25
_ERROR_BACKOFF_MAX_S = 2.0
_REPORT_ERRORS_AFTER = 3


@dataclass(frozen=True, slots=True)
class DebugFrame:
    """Everything the inference thread computed for one frame (for the preview tool)."""

    frame: Frame
    raw: tuple[RawDetection, ...]
    result: DetectionFrame


class VisionPipelineImpl:
    def __init__(self, config: VisionConfig, clock: Clock, detectors: DetectorFactory) -> None:
        self._clock = clock
        self._config = config
        self._loader = DetectorLoader(detectors)
        self._buffer = LatestFrame()
        self._encoder = JpegEncoder(
            self._buffer, quality=config.jpeg_quality, max_side=config.stream_max_side
        )
        self._subscribers: dict[object, Callable[[DetectionFrame], None]] = {}
        #: Optional hook for development tools. Called on the inference thread.
        self.on_debug: Callable[[DebugFrame], None] | None = None

        self._loop: asyncio.AbstractEventLoop | None = None
        self._spec: SourceSpec | None = None
        self._capture: CaptureWorker | None = None
        self._inference: threading.Thread | None = None
        self._stopping = threading.Event()

        self._fps = FpsMeter(window_s=5.0)
        self._latency = LatencyWindow()
        self._inference_error: str | None = None
        self.inference_errors = 0
        self._request_prompts(config)

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        if self._inference is not None:
            return
        self._loop = asyncio.get_running_loop()
        self._stopping = threading.Event()
        self._encoder.attach(self._loop)
        self._loader.start()
        self._inference = threading.Thread(
            target=self._inference_loop, args=(self._stopping,), name="kc-inference", daemon=True
        )
        self._inference.start()
        if self._spec is not None:
            self.select_source(self._spec)

    async def stop(self) -> None:
        """Release the camera and join the threads (within about 2 s). ``start`` works again afterwards."""
        inference, self._inference = self._inference, None
        capture, self._capture = self._capture, None
        self._stopping.set()
        self._loop = None
        if capture is not None:
            capture.request_stop()
        self._buffer.begin_generation()
        self._encoder.detach()
        await asyncio.to_thread(self._join, capture, inference)

    def _join(self, *threads: threading.Thread | None) -> None:
        deadline = time.monotonic() + STOP_TIMEOUT_S
        for thread in threads:
            if thread is not None:
                thread.join(max(0.0, deadline - time.monotonic()))
                if thread.is_alive():
                    log.warning("%s is still busy; leaving it to finish in the background", thread.name)
        self._loader.stop(max(0.0, deadline - time.monotonic()))

    # ------------------------------------------------------------------ configuration

    def configure(self, config: VisionConfig) -> None:
        previous, self._config = self._config, config
        self._encoder.configure(quality=config.jpeg_quality, max_side=config.stream_max_side)
        old, new = previous.detection, config.detection
        prompts = ("target_prompts", "occluder_prompts", "distractor_prompts")
        if any(getattr(old, p) != getattr(new, p) for p in prompts):
            self._request_prompts(config)

    def _request_prompts(self, config: VisionConfig) -> None:
        try:
            self._loader.request(PromptSet.from_settings(config.detection))
        except DetectorError as exc:
            self._loader.reject(str(exc))

    def list_cameras(self) -> list[CameraInfo]:
        return cameras.enumerate_cameras()

    def select_source(self, spec: SourceSpec) -> None:
        source = create_source(spec, self._clock)  # raises SourceError; the current source keeps running
        self._spec = spec
        if self._inference is None:
            return  # opened by start()
        previous = self._capture
        if previous is not None:
            previous.request_stop()
        self._fps.reset()
        self._latency.reset()
        self._capture = CaptureWorker(
            source,
            spec,
            generation=self._buffer.begin_generation(),
            buffer=self._buffer,
            clock=self._clock,
            on_frame=self._offer_to_stream,
            predecessor=previous if spec.mode == "device" else None,
        )
        self._capture.start()

    # ------------------------------------------------------------------ frames in and out

    def ingest(self, jpeg: bytes, client_ts: int, seq: int) -> bool:
        capture = self._capture
        if capture is None or not isinstance(capture.source, IngestSource):
            return False
        return capture.source.push(jpeg)

    def latest_frame(self) -> Frame | None:
        """The newest oriented frame (development tools)."""
        return self._buffer.latest()

    def latest_jpeg(self) -> tuple[int, bytes] | None:
        return self._encoder.latest()

    async def next_jpeg(self, after_frame_id: int) -> tuple[int, bytes]:
        return await self._encoder.next(after_frame_id)

    def _offer_to_stream(self, frame: Frame) -> None:
        try:
            self._encoder.offer(frame)
        except Exception:
            log.exception("Could not encode frame %d", frame.frame_id)

    def subscribe(self, cb: Callable[[DetectionFrame], None]) -> Callable[[], None]:
        token = object()
        self._subscribers[token] = cb

        def unsubscribe() -> None:
            self._subscribers.pop(token, None)

        return unsubscribe

    def _dispatch(self, result: DetectionFrame, generation: int) -> None:
        if generation != self._buffer.generation or self._loop is None:
            return  # the source changed while this was in flight
        for cb in list(self._subscribers.values()):
            try:
                cb(result)
            except Exception:
                log.exception("A detection subscriber failed")

    # ------------------------------------------------------------------ status

    def status(self) -> VisionStatus:
        detection, detector = self._config.detection, self._loader.detector
        stream_fps, clients = self._encoder.stats()
        return VisionStatus(
            camera=self._camera_status(),
            inference=InferenceStatus(
                fps=round(self._fps.fps(), 1),
                latency_ms_p50=round(self._latency.percentile(50), 1),
                latency_ms_p95=round(self._latency.percentile(95), 1),
                model=detector.name if detector is not None else None,
                imgsz=detection.imgsz,
                device=detector.device if detector is not None else "cpu",
            ),
            stream=StreamStatus(fps=stream_fps, clients=clients),
        )

    def _camera_status(self) -> CameraStatus:
        capture, spec = self._capture, self._spec
        state = capture.snapshot() if capture is not None else CaptureState("idle")
        # The contract has no field for detector problems; a camera problem takes precedence.
        error = state.error or self._loader.error or self._inference_error
        return CameraStatus(
            state=state.state,
            mode=spec.mode if spec is not None else "browser",
            source_label=capture.source.label if capture is not None else None,
            camera_key=capture.source.camera_key if capture is not None else None,
            width=state.width,
            height=state.height,
            fps=state.fps,
            error=error,
        )

    # ------------------------------------------------------------------ inference thread

    def _inference_loop(self, stopping: threading.Event) -> None:
        tracker, quality = ByteTracker(), QualityAnalyzer()
        generation, last_id, failures = -1, 0, 0
        due = time.monotonic()
        while not stopping.is_set():
            detector = self._loader.detector
            if detector is None:
                stopping.wait(0.05)
                continue
            # Wait first, then take the newest frame: the result is as fresh as possible.
            if stopping.wait(max(0.0, due - time.monotonic())):
                return
            frame = self._buffer.get_newer_than(last_id, _POLL_S)
            if frame is None:
                continue
            started = time.monotonic()
            last_id = frame.frame_id
            due = self._next_due(due, started, frame)
            if frame.generation != generation:
                generation = frame.generation
                tracker.reset()
                quality.reset()
            try:
                self._process(frame, detector, tracker, quality, started)
                failures, self._inference_error = 0, None
            except Exception as exc:  # one bad frame must never end inference
                self.inference_errors += 1
                failures += 1
                if failures == 1 or failures % 50 == 0:
                    log.exception("Inference failed on frame %d", frame.frame_id)
                if failures >= _REPORT_ERRORS_AFTER:
                    self._inference_error = f"Detection keeps failing: {type(exc).__name__}: {exc}"
                stopping.wait(min(0.05 * 2**failures, _ERROR_BACKOFF_MAX_S))
            finally:
                self._buffer.mark_consumed(frame.frame_id)

    def _next_due(self, due: float, started: float, frame: Frame) -> float:
        """When the next inference may start."""
        interval = 1 / self._config.detection.inference_fps
        capture = self._capture
        if capture is not None and capture.source.lossless:
            return started
        if capture is not None and isinstance(capture.source, IngestSource):
            # The browser already sends at the inference rate. Throttling to the same rate again would
            # drop frames whenever the two clocks drift, so only cut in when it sends far too fast.
            interval *= 0.5
        # Keep the average rate, but don't make up for lost time with a burst.
        return max(due + interval, started + interval / 2)

    def _process(
        self,
        frame: Frame,
        detector: Detector,
        tracker: ByteTracker,
        quality: QualityAnalyzer,
        started: float,
    ) -> None:
        config = self._config
        params = FilterParams.from_settings(config.detection)
        tracker.params = TrackerParams(conf_new=config.detection.conf_new, buffer_s=config.tracker_buffer_s)

        conf = min(params.conf_keep, params.conf_occluder, params.conf_distractor)
        raw = detector.detect(frame, imgsz=config.detection.imgsz, conf=conf)
        kept = filter_detections(raw, params, frame_aspect=frame.width / frame.height)
        targets = tuple(
            self._detection(t.detection, t.track_id, frame)
            for t in tracker.update(kept.targets, frame.track_ms)
        )
        occluders = tuple(self._detection(d, None, frame) for d in kept.occluders)
        frame_quality: FrameQuality = quality.analyze(frame.image)
        elapsed_ms = (time.monotonic() - started) * 1000
        result = DetectionFrame(
            frame_id=frame.frame_id,
            captured_mono_ms=frame.mono_ms,
            captured_wall_ms=frame.wall_ms,
            width=frame.width,
            height=frame.height,
            targets=targets,
            occluders=occluders,
            quality=frame_quality,
            inference_ms=round(elapsed_ms),
        )
        self._latency.add(elapsed_ms)
        self._fps.tick()
        if self.on_debug is not None:
            self.on_debug(DebugFrame(frame, tuple(raw), result))
        loop = self._loop
        if loop is not None:
            try:
                loop.call_soon_threadsafe(self._dispatch, result, frame.generation)
            except RuntimeError:  # the loop closed without stop()
                log.debug("Event loop closed; dropping a detection frame")

    @staticmethod
    def _detection(d: RawDetection, track_id: int | None, frame: Frame) -> Detection:
        appearance = measure_appearance(frame.image, d.bbox) if d.role == "target" else None
        return Detection(d.bbox, min(1.0, d.score), d.label, d.role, track_id, appearance)


def create_pipeline(config: VisionConfig, clock: Clock) -> VisionPipeline:
    """Build the real vision pipeline (camera/stream/file/ingest → detections).

    ``KC_DETECTOR`` selects another detector, e.g. ``fake-oracle`` to run the ``test`` source without a model.
    """
    name = os.environ.get("KC_DETECTOR") or DEFAULT_DETECTOR
    return VisionPipelineImpl(config, clock, detector_factory(name))
