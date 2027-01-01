"""Geographic helpers: Web-Mercator tile math and polygon projection.

The tile functions follow the standard slippy-map scheme used by
OpenStreetMap and Esri World Imagery, so a ``center`` + ``zoom`` config can
be turned into a mosaic of 256x256 tiles.
"""

from __future__ import annotations

import math
from typing import Iterable, List, Sequence, Tuple

TILE_SIZE = 256
Point = Tuple[float, float]


def clamp_latitude(lat: float) -> float:
    """Clamp latitude to the Web-Mercator valid range."""
    return max(-85.05112878, min(85.05112878, lat))


def latlon_to_tile(lat: float, lon: float, zoom: int) -> Tuple[int, int]:
    """Return the (x, y) tile indices containing ``lat``/``lon`` at ``zoom``."""
    if zoom < 0 or zoom > 22:
        raise ValueError(f"zoom must be between 0 and 22, got {zoom}")
    lat = clamp_latitude(lat)
    n = 2**zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (max(0, min(n - 1, x)), max(0, min(n - 1, y)))


def latlon_to_world_pixel(lat: float, lon: float, zoom: int) -> Point:
    """Return global pixel coordinates of ``lat``/``lon`` at ``zoom``."""
    lat = clamp_latitude(lat)
    scale = TILE_SIZE * (2**zoom)
    x = (lon + 180.0) / 360.0 * scale
    lat_rad = math.radians(lat)
    y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * scale
    return (x, y)


def tile_bounds(x: int, y: int, zoom: int) -> Tuple[float, float, float, float]:
    """Return (west, south, east, north) lon/lat bounds of a tile."""
    n = 2**zoom
    west = x / n * 360.0 - 180.0
    east = (x + 1) / n * 360.0 - 180.0
    north = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    south = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n))))
    return (west, south, east, north)


def project_polygon(
    points: Iterable[Sequence[float]], width: int, height: int
) -> List[Point]:
    """Project normalized [0..1] polygon points into pixel coordinates."""
    projected: List[Point] = []
    for point in points:
        if len(point) != 2:
            raise ValueError(f"polygon point must be [x, y], got {point!r}")
        nx, ny = float(point[0]), float(point[1])
        if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
            raise ValueError(
                f"polygon point {point!r} is outside normalized 0..1 range"
            )
        projected.append((nx * width, ny * height))
    return projected


def polygon_from_geojson(data: dict) -> List[List[float]]:
    """Extract the first polygon ring from a GeoJSON object.

    Accepts a Polygon geometry, a Feature, or a FeatureCollection.
    Coordinates are returned as-is ([lon, lat] pairs); callers that need
    normalized points should normalize against their map bounds.
    """
    geometry = data
    if data.get("type") == "Feature":
        geometry = data.get("geometry") or {}
    elif data.get("type") == "FeatureCollection":
        features = data.get("features") or []
        if not features:
            raise ValueError("GeoJSON FeatureCollection has no features")
        geometry = features[0].get("geometry") or {}
    if geometry.get("type") != "Polygon":
        raise ValueError(
            f"expected GeoJSON Polygon, got {geometry.get('type')!r}"
        )
    rings = geometry.get("coordinates") or []
    if not rings or len(rings[0]) < 3:
        raise ValueError("GeoJSON polygon ring needs at least 3 points")
    return [[float(x), float(y)] for x, y in rings[0]]


def normalize_geojson_ring(
    ring: Sequence[Sequence[float]],
    bounds: Tuple[float, float, float, float],
) -> List[List[float]]:
    """Normalize [lon, lat] ring points into 0..1 map coordinates.

    ``bounds`` is (west, south, east, north). Latitude is flipped so that
    north is y=0, matching image coordinates.
    """
    west, south, east, north = bounds
    if east == west or north == south:
        raise ValueError("bounds must have non-zero width and height")
    normalized = []
    for lon, lat in ring:
        nx = (float(lon) - west) / (east - west)
        ny = (north - float(lat)) / (north - south)
        normalized.append([min(1.0, max(0.0, nx)), min(1.0, max(0.0, ny))])
    return normalized
