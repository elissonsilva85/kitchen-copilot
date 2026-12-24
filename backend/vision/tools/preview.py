"""Show what vision sees: raw boxes, tracks, occluders, quality flags and speed.

    python -m backend.vision.tools.preview --source test --detector fake-oracle
    python -m backend.vision.tools.preview --source file:data/recordings/rehearsal.mp4
    python -m backend.vision.tools.preview --source http://<phone>:4747/video
    python -m backend.vision.tools.preview --source test --headless --out data/recordings/p.mp4 --seconds 10

Thin gray boxes are raw target detections, green ones are tracks (with their ID), magenta ones are
occluders and blue ones distractors. Press q or Esc to quit.
"""

from __future__ import annotations

import argparse
import asyncio
import time
from pathlib import Path

import cv2

from backend.shared.types import BBox, VisionStatus
from backend.vision.detectors.registry import detector_factory
from backend.vision.frame_buffer import Image
from backend.vision.pipeline import DebugFrame
from backend.vision.tools import common

_GRAY, _GREEN, _MAGENTA, _BLUE = (170, 170, 170), (80, 230, 80), (230, 60, 230), (240, 140, 40)
_RAW_COLORS = {"target": _GRAY, "occluder": _MAGENTA, "distractor": _BLUE}
_OUT_FPS = 20
_WINDOW = "kitchen-copilot vision"


def _text(image: Image, text: str, x: int, y: int, color: tuple[int, int, int], scale: float = 0.5) -> None:
    (width, height), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    cv2.rectangle(image, (x - 2, y - height - 3), (x + width + 2, y + baseline), (25, 25, 25), -1)
    cv2.putText(image, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def _box(image: Image, box: BBox, color: tuple[int, int, int], thickness: int) -> tuple[int, int]:
    height, width = image.shape[:2]
    top_left = (round(box.x * width), round(box.y * height))
    cv2.rectangle(image, top_left, (round(box.x2 * width), round(box.y2 * height)), color, thickness)
    return top_left


def draw(image: Image, debug: DebugFrame | None, status: VisionStatus) -> Image:
    canvas = image.copy()
    if debug is not None:
        for raw in debug.raw:
            x, y = _box(canvas, raw.bbox, _RAW_COLORS[raw.role], 1)
            if raw.role != "target":
                _text(canvas, f"{raw.label} {raw.score:.2f}", x, max(12, y - 4), _RAW_COLORS[raw.role], 0.4)
        for det in debug.result.targets:
            x, y = _box(canvas, det.bbox, _GREEN, 2)
            brown = f" brown {det.appearance.brown_score:.2f}" if det.appearance else ""
            _text(canvas, f"#{det.track_id} {det.label} {det.score:.2f}{brown}", x, max(14, y - 6), _GREEN)
        quality = debug.result.quality
        color = (60, 60, 255) if quality.degraded else (220, 220, 220)
        _text(
            canvas,
            f"blur {quality.blur:.0f}  light {quality.brightness:.0f}  motion {quality.global_motion:.1f}"
            f"  {' '.join(quality.reasons) or 'ok'}",
            10,
            canvas.shape[0] - 12,
            color,
        )
    inference, camera = status.inference, status.camera
    hud = (
        f"{camera.state} {camera.fps or 0:.0f} fps | {inference.model or 'loading detector'} "
        f"{inference.fps:.1f} fps p50 {inference.latency_ms_p50:.0f} ms p95 {inference.latency_ms_p95:.0f} ms"
    )
    _text(canvas, hud, 10, 20, (255, 255, 255))
    if error := camera.error or inference.error:
        _text(canvas, error[:110], 10, 42, (60, 60, 255))
    return canvas


async def run(args: argparse.Namespace) -> None:
    config = common.detection_config(args)
    latest: list[DebugFrame] = []
    writer: cv2.VideoWriter | None = None
    size: tuple[int, int] | None = None
    ids: set[int] = set()
    async with common.running_pipeline(
        args.source, config, detector_factory(args.detector), replay_fps=args.fps
    ) as pipeline:
        pipeline.on_debug = lambda debug: latest.__setitem__(slice(None), [debug])
        pipeline.subscribe(lambda f: ids.update(t.track_id for t in f.targets if t.track_id is not None))
        if args.headless:
            await common.wait_for_detector(pipeline)
        end = time.monotonic() + args.seconds if args.seconds else float("inf")
        due, reported = time.monotonic(), ""
        while time.monotonic() < end:
            frame, status = pipeline.latest_frame(), pipeline.status()
            line = (
                f"camera: {status.camera.state} {status.camera.error or status.inference.error or ''}".strip()
            )
            if line != reported:
                print(line)
                reported = line
            if status.camera.state == "idle":
                break  # end of a non-looping file
            if frame is not None:
                canvas = draw(frame.image, latest[0] if latest else None, status)
                if args.out is not None:
                    if writer is None:
                        size = (canvas.shape[1], canvas.shape[0])
                        args.out.parent.mkdir(parents=True, exist_ok=True)
                        fourcc = cv2.VideoWriter.fourcc(*"mp4v")
                        writer = cv2.VideoWriter(str(args.out), fourcc, _OUT_FPS, size)
                    if (canvas.shape[1], canvas.shape[0]) == size:
                        writer.write(canvas)
                if not args.headless:
                    cv2.imshow(_WINDOW, canvas)
            if not args.headless and cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
            due = max(due + 1 / _OUT_FPS, time.monotonic())
            await asyncio.sleep(max(0.001, due - time.monotonic()))
        status = pipeline.status()
    if writer is not None:
        writer.release()
        print(f"Wrote {args.out}")
    inference = status.inference
    print(
        f"{inference.model}: {inference.fps} fps, p50 {inference.latency_ms_p50} ms, "
        f"p95 {inference.latency_ms_p95} ms. Track IDs seen: {sorted(ids) or 'none'}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--source", type=common.parse_source, required=True, help=common.SOURCE_HELP)
    common.add_detection_args(parser)
    parser.add_argument("--headless", action="store_true", help="no window")
    parser.add_argument("--out", type=Path, help="also write the annotated video here (.mp4)")
    parser.add_argument("--seconds", type=float, help="stop after this long (default: until q)")
    args = parser.parse_args()
    if args.headless and not args.seconds:
        parser.error("--headless needs --seconds")
    common.run_tool(run(args))


if __name__ == "__main__":
    main()
