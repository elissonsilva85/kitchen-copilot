from __future__ import annotations

import itertools

import numpy as np
import pytest

from backend.shared.types import BBox
from backend.vision.orientation import Rotation, orient_bbox, orient_image, unorient_bbox

ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)
BOX = BBox(0.1, 0.2, 0.3, 0.15)


@pytest.mark.parametrize(("rotation", "mirror"), list(itertools.product(ROTATIONS, (False, True))))
def test_boxes_follow_the_pixels_and_round_trip(rotation: Rotation, mirror: bool) -> None:
    image = np.zeros((200, 400, 3), np.uint8)
    image[40:70, 40:160] = 255  # BOX in pixels
    oriented = orient_image(image, rotation, mirror)
    assert oriented.shape[:2] == ((400, 200) if rotation in (90, 270) else (200, 400))
    ys, xs = np.nonzero(oriented[:, :, 0])
    height, width = oriented.shape[:2]
    found = (xs.min() / width, ys.min() / height, (xs.max() + 1) / width, (ys.max() + 1) / height)
    assert orient_bbox(BOX, rotation, mirror).xyxy == pytest.approx(found)
    assert unorient_bbox(orient_bbox(BOX, rotation, mirror), rotation, mirror).xyxy == pytest.approx(BOX.xyxy)
