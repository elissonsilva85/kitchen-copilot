"""Record a source to a video, or to a folder of browser-like JPEGs for ``ingest-replay:``.

    python -m backend.vision.tools.record --source http://<phone>:4747/video \\
        --out data/recordings/x.mp4 --seconds 180
    python -m backend.vision.tools.record --source file:data/recordings/x.mp4 \\
        --out data/recordings/x_frames --seconds 60
"""

from __future__ import annotations

import argparse
import asyncio
import time
from pathlib import Path

import cv2

from backend.shared.schemas import DetectionSettings
from backend.shared.types import VisionConfig
from backend.vision.detectors.registry import detector_factory
from backend.vision.tools import common

_VIDEO_FPS = 30


async def run(args: argparse.Namespace) -> None:
    video = args.out.suffix.lower() == ".mp4"
    fps = _VIDEO_FPS if video else args.jpeg_fps
    (args.out.parent if video else args.out).mkdir(parents=True, exist_ok=True)
    config = VisionConfig(DetectionSettings(), stream_max_side=common.INGEST_MAX_SIDE, jpeg_quality=80)
    writer: cv2.VideoWriter | None = None
    size: tuple[int, int] | None = None
    written = 0
    async with common.running_pipeline(args.source, config, detector_factory("fake-empty")) as pipeline:
        opened = time.monotonic()
        while pipeline.latest_frame() is None:
            if time.monotonic() - opened > args.timeout:
                raise SystemExit(f"error: no frames. {pipeline.status().camera.error or ''}")
            await asyncio.sleep(0.05)
        started = time.monotonic()
        while (elapsed := time.monotonic() - started) < args.seconds:
            frame = pipeline.latest_frame()
            if pipeline.status().camera.state == "idle" or frame is None:
                break
            # Write at a constant rate: repeat a frame when the camera is slower, so playback is real time.
            while written <= elapsed * fps:
                if video:
                    if writer is None:
                        size = (frame.width, frame.height)
                        fourcc = cv2.VideoWriter.fourcc(*"mp4v")
                        writer = cv2.VideoWriter(str(args.out), fourcc, fps, size)
                        if not writer.isOpened():
                            raise SystemExit(f"error: cannot write {args.out}")
                    if (frame.width, frame.height) == size:
                        writer.write(frame.image)
                else:
                    encoded = pipeline.latest_jpeg()
                    if encoded is not None:
                        (args.out / f"frame_{written:06d}.jpg").write_bytes(encoded[1])
                written += 1
            await asyncio.sleep(max(0.001, started + written / fps - time.monotonic()))
    if writer is not None:
        writer.release()
    print(f"Wrote {written} frames ({written / fps:.1f} s) to {args.out}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--source", type=common.parse_source, required=True, help=common.SOURCE_HELP)
    parser.add_argument("--out", type=Path, required=True, help="a .mp4 file, or a folder for JPEGs")
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--jpeg-fps", type=float, default=4, help="rate for JPEG folders")
    parser.add_argument("--timeout", type=float, default=15, help="seconds to wait for the first frame")
    args = parser.parse_args()
    if args.out.suffix and args.out.suffix.lower() != ".mp4":
        parser.error("--out must be a .mp4 file or a folder")
    if args.out.exists() and (args.out.is_file() or any(args.out.iterdir())):
        parser.error(f"{args.out} already exists")
    common.run_tool(run(args))


if __name__ == "__main__":
    main()
