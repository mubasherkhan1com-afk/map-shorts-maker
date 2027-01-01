"""Tests for map-shorts-maker (run: python -m pytest tests/)."""

import json
from pathlib import Path

import pytest
from PIL import Image

from map_shorts_maker.captions import (
    active_word_index,
    auto_time_captions,
    group_into_lines,
)
from map_shorts_maker.geo import (
    latlon_to_tile,
    latlon_to_world_pixel,
    normalize_geojson_ring,
    polygon_from_geojson,
    project_polygon,
    tile_bounds,
)
from map_shorts_maker.render import (
    FrameRenderer,
    MapShortConfig,
    ease_in_out_cubic,
    ease_out_back,
    ease_out_cubic,
    example_config,
    make_sample_map,
    phase_progress,
)


def test_tile_math_known_values():
    # Null island at zoom 1 is the south-east tile of the 2x2 grid.
    assert latlon_to_tile(0.0, 0.0, 1) == (1, 1)
    # Lahore, Pakistan at zoom 6.
    x, y = latlon_to_tile(31.55, 74.34, 6)
    west, south, east, north = tile_bounds(x, y, 6)
    assert west <= 74.34 <= east
    assert south <= 31.55 <= north


def test_world_pixel_center():
    x, y = latlon_to_world_pixel(0.0, 0.0, 0)
    assert (x, y) == (128.0, 128.0)


def test_easing_endpoints_and_monotonic():
    for fn in (ease_out_cubic, ease_in_out_cubic):
        assert fn(0.0) == 0.0
        assert fn(1.0) == 1.0
        values = [fn(t / 10) for t in range(11)]
        assert values == sorted(values)
    assert ease_out_back(1.0) == pytest.approx(1.0)
    assert ease_out_back(0.8) > 1.0  # overshoot is the point


def test_phase_progress():
    assert phase_progress(0.1, 0.2, 0.45) == 0.0
    assert phase_progress(0.45, 0.2, 0.45) == 1.0
    assert phase_progress(0.325, 0.2, 0.45) == pytest.approx(0.5)


def test_polygon_projection_and_validation():
    points = project_polygon([[0, 0], [1, 0.5], [0.5, 1]], 720, 1280)
    assert points == [(0.0, 0.0), (720.0, 640.0), (360.0, 1280.0)]
    with pytest.raises(ValueError):
        project_polygon([[1.2, 0.5]], 720, 1280)


def test_geojson_polygon_normalization():
    data = {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[70, 30], [75, 30], [75, 35], [70, 35], [70, 30]]],
        },
    }
    ring = polygon_from_geojson(data)
    normalized = normalize_geojson_ring(ring, (65, 25, 80, 40))
    assert normalized[0] == pytest.approx([1 / 3, 2 / 3])
    assert all(0.0 <= v <= 1.0 for point in normalized for v in point)


def test_caption_auto_timing_and_active_word():
    words = auto_time_captions("Ruko ruko ye trick dekho", 5.0, start_at=1.0)
    assert len(words) == 5
    assert words[0].start == 1.0
    assert words[-1].end == pytest.approx(6.0)
    assert active_word_index(words, words[2].start + 0.01) == 2
    lines = group_into_lines(words, max_words=2)
    assert lines == [[0, 1], [2, 3], [4]]


def test_config_validation():
    with pytest.raises(ValueError):
        MapShortConfig.from_dict({"duration": 5}, Path("."))  # no map/center
    with pytest.raises(ValueError):
        MapShortConfig.from_dict(
            {"map_image": "x.png", "pin": [2, 0.5]}, Path(".")
        )
    cfg = MapShortConfig.from_dict(example_config(), Path("."))
    assert cfg.width == 720 and cfg.height == 1280
    assert cfg.resolved_captions()


def test_frame_render_size_and_phases():
    cfg = MapShortConfig.from_dict(example_config(), Path("."))
    renderer = FrameRenderer(cfg, make_sample_map((540, 720)))
    for time_s in (0.0, 1.8, 4.5, 5.9):  # globe, zoom, map, late map
        frame = renderer.render_frame(time_s)
        assert isinstance(frame, Image.Image)
        assert frame.size == (720, 1280)
        assert frame.mode == "RGB"
