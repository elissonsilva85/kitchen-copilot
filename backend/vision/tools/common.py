"""Shared by the command-line tools: source syntax, configuration, browser-mode replay."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import cv2

from backend.shared.schemas import URL_SCHEMES, DetectionSettings
from backend.shared.types import SourceError, SourceSpec, VisionConfig
from backend.vision.detectors.base import DetectorFactory
from backend.vision.detectors.registry import DEFAULT_DETECTOR, DETECTORS
from backend.vision.pipeline import VisionPipelineImpl

SOURCE_HELP = (
    "0 (device index) | key:<camera_key> | http(s)://… | rtsp(s)://… | file:<video> | test | "
    "ingest-replay:<folder of JPEGs> (reproduces browser mode)"
)
INGEST_MAX_SIDE = 960  # what the frontend uploads (CONTRACT §3)
IMGSZ = (320, 416, 480, 640, 800)


class SystemClock:
    def mono_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000

    def wall_ms(self) -> int:
        return time.time_ns() // 1_000_000


@dataclass(frozen=True, slots=True)
class ToolSource:
    spec: SourceSpec
    replay: Path | None = None


def parse_source(text: str, *, loop: bool = True, realtime: bool = True) -> ToolSource:
    """Parse ``--source``. File paths are relative to the current folder, unlike in the API."""
    if text == "test":
        return ToolSource(SourceSpec(mode="test"))
    if text.isdigit():
        return ToolSource(SourceSpec(mode="device", device_index=int(text)))
    if text.lower().startswith(URL_SCHEMES):
        return ToolSource(SourceSpec(mode="url", url=text))
    kind, _, value = text.partition(":")
    if value and kind == "key":
        return ToolSource(SourceSpec(mode="device", camera_key=value))
    if value and kind == "file":
        path = str(Path(value).expanduser().resolve())
        return ToolSource(SourceSpec(mode="file", path=path, loop=loop, realtime=realtime))
    if value and kind == "ingest-replay":
        folder = Path(value).expanduser()
        if not replay_files(folder):
            raise argparse.ArgumentTypeError(f"no .jpg files in {folder}")
        return ToolSource(SourceSpec(mode="browser", width=960, height=540), replay=folder)
    raise argparse.ArgumentTypeError(f"unknown source '{text}'. Use: {SOURCE_HELP}")


def replay_files(folder: Path) -> list[Path]:
    """JPEGs in natural order (frame2 before frame10)."""

    def natural(path: Path) -> list[tuple[int, str]]:
        return [(int(p), "") if p.isdigit() else (-1, p) for p in re.split(r"(\d+)", path.name)]

    return sorted((p for p in folder.glob("*") if p.suffix.lower() in (".jpg", ".jpeg")), key=natural)


def ingest_jpeg(path: Path) -> bytes:
    """A frame the way the browser would upload it: long side ≤ 960 px, quality 80."""
    image = cv2.imread(str(path))
    if image is None:
        return path.read_bytes()
    height, width = image.shape[:2]
    scale = INGEST_MAX_SIDE / max(height, width)
    if scale >= 1:
        return path.read_bytes()
    size = (round(width * scale), round(height * scale))
    resized = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    data: bytes = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
    return data


async def feed_replay(pipeline: VisionPipelineImpl, folder: Path, fps: float) -> None:
    """Push the folder's frames through ``ingest`` in a loop, like the frontend does."""
    files, seq = replay_files(folder), 0
    while True:
        started = time.monotonic()
        jpeg = await asyncio.to_thread(ingest_jpeg, files[seq % len(files)])
        if not pipeline.ingest(jpeg, SystemClock().wall_ms(), seq):
            logging.getLogger(__name__).warning("Frame rejected: %s", files[seq % len(files)])
        seq += 1
        await asyncio.sleep(max(0.0, 1 / fps - (time.monotonic() - started)))


@asynccontextmanager
async def running_pipeline(
    source: ToolSource, config: VisionConfig, detectors: DetectorFactory, *, replay_fps: float = 4.0
) -> AsyncIterator[VisionPipelineImpl]:
    pipeline = VisionPipelineImpl(config, SystemClock(), detectors)
    await pipeline.start()
    feeder: asyncio.Task[None] | None = None
    try:
        pipeline.select_source(source.spec)
        if source.replay is not None:
            feeder = asyncio.create_task(feed_replay(pipeline, source.replay, replay_fps))
        yield pipeline
    finally:
        if feeder is not None:
            feeder.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await feeder
        await pipeline.stop()


async def wait_for_detector(pipeline: VisionPipelineImpl, timeout_s: float = 600.0) -> None:
    """Loading can include a first-time download. Raises ``SystemExit`` if it can't work."""
    deadline = time.monotonic() + timeout_s
    while pipeline.status().inference.model is None:
        error = pipeline.status().inference.error
        if error or time.monotonic() > deadline:
            raise SystemExit(f"error: {error or 'the detector did not load in time'}")
        await asyncio.sleep(0.05)


def add_detection_args(parser: argparse.ArgumentParser) -> None:
    defaults = DetectionSettings()
    parser.add_argument("--detector", default=DEFAULT_DETECTOR, choices=DETECTORS)
    parser.add_argument("--imgsz", type=int, default=defaults.imgsz, choices=IMGSZ)
    parser.add_argument("--fps", type=float, default=defaults.inference_fps, help="inference rate")
    parser.add_argument("--conf", type=float, default=defaults.conf_new, help="score to start a track")
    parser.add_argument("--targets", help="comma-separated target prompts (default: steak, …)")


def detection_config(args: argparse.Namespace) -> VisionConfig:
    values: dict[str, object] = {"imgsz": args.imgsz, "inference_fps": args.fps, "conf_new": args.conf}
    if args.targets:
        values["target_prompts"] = [t.strip() for t in args.targets.split(",")]
    return VisionConfig(detection=DetectionSettings.model_validate(values))


def run_tool(main: object) -> None:
    """Run an async tool with readable errors."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main)  # type: ignore[arg-type]
    except SourceError as exc:
        raise SystemExit(f"error: {exc.message}") from exc
    except KeyboardInterrupt:
        raise SystemExit(130) from None
