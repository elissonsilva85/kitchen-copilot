"""Fetch everything vision needs once, so later runs work fully offline.

    python -m backend.vision.tools.download_models
    python -m backend.vision.tools.download_models --prompts "chicken breast,salmon fillet"
    python -m backend.vision.tools.download_models --detector yoloe

The default prompts need only the 26 MB checkpoint. Prompts outside the bundled vocabulary also need
the CLIP package and its 340 MB weights, once.
"""

from __future__ import annotations

import argparse
import logging

from backend.shared.schemas import DetectionSettings
from backend.vision.detectors.base import DetectorError, PromptSet
from backend.vision.detectors.embeddings import TextEmbeddings
from backend.vision.detectors.registry import detector_factory
from backend.vision.paths import models_dir


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--detector", default="world", choices=("world", "yoloe"))
    parser.add_argument("--prompts", help="comma-separated extra prompts to embed now (YOLO-World)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        detector = detector_factory(args.detector)(PromptSet.from_settings(DetectionSettings()))
        extra = [p.strip() for p in (args.prompts or "").split(",") if p.strip()]
        if extra:
            TextEmbeddings().get(extra)
    except DetectorError as exc:
        raise SystemExit(f"error: {exc}") from exc
    print(f"Ready: {detector.name} on {detector.device}. Files are in {models_dir().resolve()}")


if __name__ == "__main__":
    main()
