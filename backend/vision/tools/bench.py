"""Measure inference speed while the capture and JPEG stream run at full rate, as in production.

    python -m backend.vision.tools.bench --source test --seconds 20 --imgsz 640,480 --detector world,yoloe

Inference runs as fast as it can here (production throttles it to ``inference_fps``), so its FPS is
the capacity and CPU% the worst case. Prints a Markdown table.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import time

import psutil

from backend.shared.schemas import DetectionSettings
from backend.shared.types import SourceError, VisionConfig
from backend.vision.detectors.registry import DETECTORS, detector_factory
from backend.vision.metrics import LatencyWindow
from backend.vision.pipeline import VisionPipelineImpl
from backend.vision.tools import common

_WARMUP_S = 1.5


async def _watch_stream(pipeline: VisionPipelineImpl, counter: list[int]) -> None:
    last = 0
    with contextlib.suppress(SourceError):
        while True:
            last, _ = await pipeline.next_jpeg(last)
            counter[0] += 1


async def measure(source: common.ToolSource, detector: str, imgsz: int, seconds: float, fps: float) -> str:
    detection = DetectionSettings.model_validate({"imgsz": imgsz, "inference_fps": fps})
    process, streamed, latency = psutil.Process(), [0], LatencyWindow(100_000)
    async with common.running_pipeline(
        source, VisionConfig(detection=detection), detector_factory(detector), replay_fps=min(fps, 5)
    ) as pipeline:
        await common.wait_for_detector(pipeline)
        watcher = asyncio.create_task(_watch_stream(pipeline, streamed))
        await asyncio.sleep(_WARMUP_S)
        status = pipeline.status()
        if status.camera.state != "live":
            raise SystemExit(f"error: camera is {status.camera.state}: {status.camera.error}")
        frames = [0]

        def count(ms: int) -> None:
            frames[0] += 1
            latency.add(ms)

        streamed[0] = 0
        process.cpu_percent()
        started = time.monotonic()
        unsubscribe = pipeline.subscribe(lambda f: count(f.inference_ms))
        await asyncio.sleep(seconds)
        elapsed = time.monotonic() - started
        unsubscribe()
        cpu = process.cpu_percent() / (psutil.cpu_count() or 1)
        rss = process.memory_info().rss / 1e6
        inference_fps, stream_fps = frames[0] / elapsed, streamed[0] / elapsed
        model = pipeline.status().inference.model
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher
    return (
        f"| {model} | {imgsz} | {latency.percentile(50):.0f} | {latency.percentile(95):.0f} "
        f"| {inference_fps:.1f} | {stream_fps:.1f} | {cpu:.0f} | {rss:.0f} |"
    )


async def run(args: argparse.Namespace) -> None:
    rows = []
    for detector in args.detector:
        for imgsz in args.imgsz:
            rows.append(await measure(args.source, detector, imgsz, args.seconds, args.fps))
    print(f"\nLogical CPUs: {psutil.cpu_count()}\n")
    print("| Detector | imgsz | p50 ms | p95 ms | Inference FPS | Stream FPS | CPU % (all cores) | RSS MB |")
    print("|---|---|---|---|---|---|---|---|")
    print("\n".join(rows))


def _detectors(text: str) -> list[str]:
    names = text.split(",")
    if unknown := [n for n in names if n not in DETECTORS]:
        raise argparse.ArgumentTypeError(f"unknown detector(s): {', '.join(unknown)}")
    return names


def _sizes(text: str) -> list[int]:
    try:
        sizes = [int(s) for s in text.split(",")]
    except ValueError:
        sizes = [0]
    if any(s not in common.IMGSZ for s in sizes):
        raise argparse.ArgumentTypeError(f"imgsz must be among {common.IMGSZ}")
    return sizes


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--source", type=common.parse_source, required=True, help=common.SOURCE_HELP)
    parser.add_argument("--seconds", type=float, default=60, help="measured time per combination")
    parser.add_argument("--imgsz", type=_sizes, default=[640, 480], help="e.g. 640,480")
    parser.add_argument("--detector", type=_detectors, default=["world"], help=",".join(DETECTORS))
    parser.add_argument("--fps", type=float, default=30, help="inference rate limit (4 = like production)")
    common.run_tool(run(parser.parse_args()))


if __name__ == "__main__":
    main()
