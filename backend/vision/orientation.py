"""Rotation and mirroring, applied once right after capture.

Everything downstream (detections, zones, the stream) lives in the oriented frame. The order is
fixed: rotate clockwise first, then mirror horizontally.
"""

from __future__ import annotations

from typing import Literal, cast

import cv2

from backend.shared.types import BBox
from backend.vision.frame_buffer import Image

Rotation = Literal[0, 90, 180, 270]

_ROTATE = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


def orient_image(image: Image, rotation: Rotation, mirror: bool) -> Image:
    if rotation:
        image = cast(Image, cv2.rotate(image, _ROTATE[rotation]))
    if mirror:
        image = cast(Image, cv2.flip(image, 1))
    return image


def orient_bbox(b: BBox, rotation: Rotation, mirror: bool) -> BBox:
    """Map a normalized box from the captured frame into the oriented frame."""
    if rotation == 90:
        b = BBox(1 - b.y - b.h, b.x, b.h, b.w)
    elif rotation == 180:
        b = BBox(1 - b.x - b.w, 1 - b.y - b.h, b.w, b.h)
    elif rotation == 270:
        b = BBox(b.y, 1 - b.x - b.w, b.h, b.w)
    return BBox(1 - b.x - b.w, b.y, b.w, b.h) if mirror else b


def unorient_bbox(b: BBox, rotation: Rotation, mirror: bool) -> BBox:
    """Inverse of :func:`orient_bbox`."""
    if mirror:
        b = BBox(1 - b.x - b.w, b.y, b.w, b.h)
    inverse: dict[Rotation, Rotation] = {0: 0, 90: 270, 180: 180, 270: 90}
    return orient_bbox(b, inverse[rotation], False)
