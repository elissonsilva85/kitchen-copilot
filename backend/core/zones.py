"""Zone geometry: which zone does a box belong to?"""

from __future__ import annotations

from shapely.geometry import Point, Polygon, box
from shapely.validation import make_valid

from backend.shared.schemas import ZoneConfig
from backend.shared.types import BBox

MIN_OVERLAP = 0.5
TINY_AREA = 1e-4  # below this the overlap ratio is noise: use the center point
_TIE = 1e-6


class ZoneMap:
    """Zone polygons in recipe order (ties go to the later zone)."""

    def __init__(self, config: ZoneConfig | None, order: list[str]) -> None:
        shapes = {z.id: z.shape for z in config.zones} if config else {}
        self._polygons = [
            (zone_id, make_valid(Polygon(shape.points)))
            for zone_id in order
            if (shape := shapes.get(zone_id)) is not None
        ]
        self.complete = len(self._polygons) == len(order)
        self.updated_at = config.updated_at if config else None

    def overlaps(self, bbox: BBox) -> dict[str, float]:
        """Zone id → share of the box's area inside that zone."""
        if bbox.area < TINY_AREA:
            center = Point(bbox.center)
            return {zone_id: float(poly.covers(center)) for zone_id, poly in self._polygons}
        rect = box(*bbox.xyxy)
        return {zone_id: poly.intersection(rect).area / rect.area for zone_id, poly in self._polygons}

    def best_zone(self, bbox: BBox) -> str | None:
        best: str | None = None
        best_ratio = 0.0
        for zone_id, ratio in self.overlaps(bbox).items():
            if ratio >= MIN_OVERLAP - _TIE and ratio >= best_ratio - _TIE:
                best, best_ratio = zone_id, max(ratio, best_ratio)
        return best
