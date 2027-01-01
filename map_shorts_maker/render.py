"""Frame renderer: globe intro, zoom transition, map scene, captions.

Every frame is drawn with Pillow at the output resolution (optionally
supersampled) and either saved as PNGs or piped straight into FFmpeg.
No map API key is needed: supply your own map image, or let the tool
fetch Esri World Imagery tiles for a center + zoom (see README for the
required attribution).
"""

from __future__ import annotations

import io
import json
import math
import os
import subprocess
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .captions import (
    CaptionWord,
    active_word_index,
    auto_time_captions,
    group_into_lines,
    line_for_word,
    parse_caption_words,
)
from .geo import (
    TILE_SIZE,
    latlon_to_tile,
    normalize_geojson_ring,
    polygon_from_geojson,
    project_polygon,
)

ESRI_TILE_URL = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/"
    "World_Imagery/MapServer/tile/{z}/{y}/{x}"
)
ESRI_ATTRIBUTION = "Imagery: Esri, Maxar, Earthstar Geographics"

Color = Tuple[int, int, int]

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


def load_font(size: int, font_path: Optional[str] = None) -> ImageFont.FreeTypeFont:
    """Load a bold TrueType font, falling back to Pillow's default."""
    candidates = [font_path] if font_path else []
    candidates += FONT_CANDIDATES
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default(size=size)  # type: ignore[arg-type]


# --------------------------------------------------------------------------
# Easing
# --------------------------------------------------------------------------

def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def ease_out_cubic(t: float) -> float:
    t = clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def ease_in_out_cubic(t: float) -> float:
    t = clamp01(t)
    if t < 0.5:
        return 4.0 * t**3
    return 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def ease_out_back(t: float, overshoot: float = 1.70158) -> float:
    t = clamp01(t)
    return 1.0 + (overshoot + 1.0) * (t - 1.0) ** 3 + overshoot * (t - 1.0) ** 2


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def phase_progress(progress: float, start: float, end: float) -> float:
    """Local 0..1 progress of ``progress`` inside the [start, end] phase."""
    if end <= start:
        raise ValueError("phase end must be after start")
    return clamp01((progress - start) / (end - start))


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

@dataclass
class MapShortConfig:
    """Validated configuration for one map short."""

    title: str = "Map Short"
    heading: str = ""
    info_line: str = ""
    badge: str = ""
    date_badge: str = ""
    map_image: Optional[str] = None
    center: Optional[Tuple[float, float]] = None  # (lat, lon)
    zoom: int = 6
    tile_grid: int = 3  # fetch tile_grid x tile_grid tiles around center
    highlight_polygon: List[List[float]] = field(default_factory=list)
    highlight_geojson: Optional[str] = None
    geojson_bounds: Optional[Tuple[float, float, float, float]] = None
    pin: Optional[Tuple[float, float]] = None  # normalized [x, y]
    caption_words: List[CaptionWord] = field(default_factory=list)
    caption_text: str = ""
    duration: float = 8.0
    fps: int = 30
    width: int = 720
    height: int = 1280
    highlight_color: Color = (0, 140, 70)
    highlight_alpha: int = 150
    accent_color: Color = (255, 209, 0)
    card_color: Color = (10, 18, 32)
    font_path: Optional[str] = None
    supersample: int = 1
    base_dir: Path = field(default_factory=Path.cwd)

    @classmethod
    def from_dict(cls, data: dict, base_dir: Path) -> "MapShortConfig":
        if not isinstance(data, dict):
            raise ValueError("config must be a JSON object")
        cfg = cls(base_dir=base_dir)
        cfg.title = str(data.get("title", cfg.title))
        cfg.heading = str(data.get("heading", ""))
        cfg.info_line = str(data.get("info_line", ""))
        cfg.badge = str(data.get("badge", ""))
        cfg.date_badge = str(data.get("date_badge", ""))
        cfg.map_image = data.get("map_image")
        center = data.get("center")
        if center is not None:
            if len(center) != 2:
                raise ValueError("center must be [lat, lon]")
            cfg.center = (float(center[0]), float(center[1]))
        cfg.zoom = int(data.get("zoom", cfg.zoom))
        cfg.tile_grid = int(data.get("tile_grid", cfg.tile_grid))
        cfg.highlight_polygon = [
            [float(p[0]), float(p[1])]
            for p in data.get("highlight_polygon", [])
        ]
        cfg.highlight_geojson = data.get("highlight_geojson")
        bounds = data.get("geojson_bounds")
        if bounds is not None:
            if len(bounds) != 4:
                raise ValueError("geojson_bounds must be [west, south, east, north]")
            cfg.geojson_bounds = tuple(float(v) for v in bounds)  # type: ignore[assignment]
        pin = data.get("pin")
        if pin is not None:
            if len(pin) != 2 or not all(0.0 <= float(v) <= 1.0 for v in pin):
                raise ValueError("pin must be normalized [x, y] within 0..1")
            cfg.pin = (float(pin[0]), float(pin[1]))
        if data.get("caption_words"):
            cfg.caption_words = parse_caption_words(data["caption_words"])
        cfg.caption_text = str(data.get("caption_text", ""))
        cfg.duration = float(data.get("duration", cfg.duration))
        cfg.fps = int(data.get("fps", cfg.fps))
        cfg.width = int(data.get("width", cfg.width))
        cfg.height = int(data.get("height", cfg.height))
        cfg.highlight_color = _parse_color(
            data.get("highlight_color"), cfg.highlight_color
        )
        cfg.highlight_alpha = int(data.get("highlight_alpha", cfg.highlight_alpha))
        cfg.accent_color = _parse_color(data.get("accent_color"), cfg.accent_color)
        cfg.card_color = _parse_color(data.get("card_color"), cfg.card_color)
        cfg.font_path = data.get("font_path")
        cfg.supersample = int(data.get("supersample", 1))
        cfg.validate()
        return cfg

    @classmethod
    def from_file(cls, path: Path) -> "MapShortConfig":
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(data, base_dir=path.resolve().parent)

    def validate(self) -> None:
        if self.duration <= 0:
            raise ValueError("duration must be positive")
        if self.fps < 1 or self.fps > 60:
            raise ValueError("fps must be between 1 and 60")
        if self.width < 144 or self.height < 144:
            raise ValueError("width/height must be at least 144")
        if self.map_image is None and self.center is None:
            raise ValueError("config needs either map_image or center [lat, lon]")
        if self.highlight_polygon and len(self.highlight_polygon) < 3:
            raise ValueError("highlight_polygon needs at least 3 points")
        for point in self.highlight_polygon:
            if not all(0.0 <= v <= 1.0 for v in point):
                raise ValueError(
                    f"highlight_polygon point {point} outside normalized 0..1"
                )
        if self.supersample not in (1, 2):
            raise ValueError("supersample must be 1 or 2")

    def resolved_captions(self) -> List[CaptionWord]:
        if self.caption_words:
            return self.caption_words
        if self.caption_text:
            # Start captions after the globe intro so they land on the map.
            start = self.duration * 0.35
            return auto_time_captions(
                self.caption_text, self.duration - start - 0.3, start_at=start
            )
        return []

    def resolved_highlight(self) -> List[List[float]]:
        if self.highlight_polygon:
            return self.highlight_polygon
        if self.highlight_geojson:
            path = self.base_dir / self.highlight_geojson
            data = json.loads(path.read_text(encoding="utf-8"))
            ring = polygon_from_geojson(data)
            if self.geojson_bounds is None:
                lons = [p[0] for p in ring]
                lats = [p[1] for p in ring]
                bounds = (min(lons), min(lats), max(lons), max(lats))
            else:
                bounds = self.geojson_bounds
            return normalize_geojson_ring(ring, bounds)
        return []


def _parse_color(value, default: Color) -> Color:
    if value is None:
        return default
    if isinstance(value, str) and value.startswith("#") and len(value) == 7:
        return (
            int(value[1:3], 16),
            int(value[3:5], 16),
            int(value[5:7], 16),
        )
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return tuple(max(0, min(255, int(v))) for v in value)  # type: ignore[return-value]
    raise ValueError(f"invalid color {value!r}; use #RRGGBB or [r, g, b]")


# --------------------------------------------------------------------------
# Map source
# --------------------------------------------------------------------------

def fetch_tile_mosaic(
    center: Tuple[float, float], zoom: int, grid: int = 3, timeout: float = 15.0
) -> Image.Image:
    """Fetch a ``grid`` x ``grid`` mosaic of Esri World Imagery tiles."""
    cx, cy = latlon_to_tile(center[0], center[1], zoom)
    half = grid // 2
    mosaic = Image.new("RGB", (TILE_SIZE * grid, TILE_SIZE * grid), (20, 40, 60))
    headers = {"User-Agent": "map-shorts-maker/0.1 (open-source tool)"}
    for dy in range(grid):
        for dx in range(grid):
            url = ESRI_TILE_URL.format(z=zoom, y=cy - half + dy, x=cx - half + dx)
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                tile = Image.open(io.BytesIO(response.read())).convert("RGB")
            mosaic.paste(tile, (dx * TILE_SIZE, dy * TILE_SIZE))
    return mosaic


def load_map_image(cfg: MapShortConfig) -> Image.Image:
    """Load the map from disk, or fetch tiles when only a center is given."""
    if cfg.map_image:
        path = cfg.base_dir / cfg.map_image
        if not path.exists():
            raise FileNotFoundError(f"map image not found: {path}")
        return Image.open(path).convert("RGB")
    assert cfg.center is not None  # validated earlier
    return fetch_tile_mosaic(cfg.center, cfg.zoom, cfg.tile_grid)


def make_sample_map(size: Tuple[int, int] = (1080, 1440)) -> Image.Image:
    """Generate a stylized satellite-like sample map (no network needed).

    Draws an ocean gradient, blobby landmasses with terrain shading and a
    river, so examples and tests work fully offline.
    """
    width, height = size
    img = Image.new("RGB", size, (16, 52, 84))
    draw = ImageDraw.Draw(img, "RGBA")
    for y in range(height):
        ratio = y / height
        draw.line(
            [(0, y), (width, y)],
            fill=(int(14 + 22 * ratio), int(48 + 30 * ratio), int(80 + 26 * ratio)),
        )
    land = [
        [(0.18, 0.06), (0.52, 0.02), (0.78, 0.12), (0.86, 0.30), (0.74, 0.46),
         (0.80, 0.62), (0.66, 0.80), (0.50, 0.96), (0.36, 0.86), (0.22, 0.68),
         (0.10, 0.48), (0.08, 0.24)],
        [(0.02, 0.78), (0.20, 0.74), (0.30, 0.88), (0.18, 1.0), (0.0, 1.0)],
        [(0.84, 0.72), (1.0, 0.66), (1.0, 0.92), (0.88, 0.98)],
    ]
    for shape in land:
        points = [(x * width, y * height) for x, y in shape]
        draw.polygon(points, fill=(74, 110, 62))
        draw.line(points + [points[0]], fill=(196, 178, 128), width=5)
    # Terrain shading blobs + a river.
    import random

    rng = random.Random(42)
    for _ in range(260):
        x, y = rng.uniform(0.1, 0.85) * width, rng.uniform(0.04, 0.94) * height
        r = rng.uniform(14, 70)
        shade = rng.choice([(92, 128, 70), (58, 92, 54), (128, 118, 78), (104, 96, 64)])
        draw.ellipse([x - r, y - r * 0.6, x + r, y + r * 0.6], fill=shade + (110,))
    river = [(0.55, 0.10), (0.50, 0.30), (0.56, 0.48), (0.48, 0.66), (0.52, 0.84), (0.50, 0.96)]
    draw.line(
        [(x * width, y * height) for x, y in river],
        fill=(70, 140, 190), width=9, joint="curve",
    )
    return img.filter(ImageFilter.GaussianBlur(1.2))


# --------------------------------------------------------------------------
# Frame drawing
# --------------------------------------------------------------------------

class FrameRenderer:
    """Draws individual frames for a config + map image pair."""

    def __init__(self, cfg: MapShortConfig, map_image: Image.Image):
        self.cfg = cfg
        self.map = map_image
        self.scale = cfg.supersample
        self.w = cfg.width * self.scale
        self.h = cfg.height * self.scale
        self.captions = cfg.resolved_captions()
        self.caption_lines = group_into_lines(self.captions, max_words=4)
        self.highlight = cfg.resolved_highlight()

    # -- map placement ---------------------------------------------------
    def _map_transform(self, zoom_factor: float) -> Tuple[float, float, float]:
        """Return (scale, offset_x, offset_y) mapping map px -> frame px.

        The map covers the frame; extra zoom pans gently toward the pin.
        """
        cover = max(self.w / self.map.width, self.h / self.map.height)
        scale = cover * zoom_factor
        drawn_w, drawn_h = self.map.width * scale, self.map.height * scale
        focus_x, focus_y = self.cfg.pin or (0.5, 0.5)
        # Blend between plain centering and pin-focused framing.
        center_x = (self.w - drawn_w) / 2
        center_y = (self.h - drawn_h) / 2
        pin_x = self.w * 0.5 - focus_x * drawn_w
        pin_y = self.h * 0.55 - focus_y * drawn_h
        blend = clamp01((zoom_factor - 1.0) * 2.5)
        offset_x = lerp(center_x, pin_x, blend)
        offset_y = lerp(center_y, pin_y, blend)
        offset_x = min(0.0, max(self.w - drawn_w, offset_x))
        offset_y = min(0.0, max(self.h - drawn_h, offset_y))
        return scale, offset_x, offset_y

    def _draw_map_layer(self, zoom_factor: float) -> Image.Image:
        scale, offset_x, offset_y = self._map_transform(zoom_factor)
        size = (max(1, round(self.map.width * scale)),
                max(1, round(self.map.height * scale)))
        resized = self.map.resize(size, Image.LANCZOS)
        layer = Image.new("RGB", (self.w, self.h), (10, 24, 40))
        layer.paste(resized, (round(offset_x), round(offset_y)))
        return layer

    def _to_frame(self, nx: float, ny: float, zoom_factor: float) -> Tuple[float, float]:
        scale, offset_x, offset_y = self._map_transform(zoom_factor)
        return (
            offset_x + nx * self.map.width * scale,
            offset_y + ny * self.map.height * scale,
        )

    # -- scene pieces ----------------------------------------------------
    def _background(self) -> Image.Image:
        img = Image.new("RGB", (self.w, self.h), (6, 12, 26))
        draw = ImageDraw.Draw(img, "RGBA")
        for y in range(0, self.h, 4):
            ratio = y / self.h
            draw.rectangle(
                [0, y, self.w, y + 4],
                fill=(int(6 + 10 * ratio), int(12 + 18 * ratio), int(26 + 30 * ratio)),
            )
        import random

        rng = random.Random(7)
        for _ in range(140):
            x, y = rng.uniform(0, self.w), rng.uniform(0, self.h)
            r = rng.uniform(0.8, 2.2) * self.scale
            draw.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 150))
        return img

    def _globe_frame(self, progress: float) -> Image.Image:
        frame = self._background()
        intro = ease_out_cubic(phase_progress(progress, 0.0, 0.20))
        radius = lerp(self.w * 0.30, self.w * 0.42, intro) * (0.92 + 0.08 * intro)
        cx, cy = self.w / 2, self.h * 0.46
        diameter = int(radius * 2)
        # Map texture clipped into the circle, slowly rotating (pan).
        pan = progress * self.map.width * 0.12
        texture = self.map.resize(
            (max(diameter, int(diameter * self.map.width / self.map.height)), diameter),
            Image.LANCZOS,
        )
        left = int(pan) % max(1, texture.width - diameter)
        texture = texture.crop((left, 0, left + diameter, diameter))
        mask = Image.new("L", (diameter, diameter), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, diameter, diameter], fill=255)
        frame.paste(texture, (int(cx - radius), int(cy - radius)), mask)
        # Spherical shading + atmosphere rim.
        shade = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shade)
        # Night side: soft dark limb on the right/bottom edge.
        limb = Image.new("L", (diameter, diameter), 0)
        ldraw = ImageDraw.Draw(limb)
        for i in range(40):
            inset = i * diameter / 80
            ldraw.ellipse(
                [inset, inset, diameter - inset, diameter - inset],
                outline=int(150 * (i / 40) ** 2),
                width=max(2, diameter // 70),
            )
        limb = limb.filter(ImageFilter.GaussianBlur(diameter / 28))
        dark = Image.new("RGBA", (diameter, diameter), (0, 0, 24, 255))
        dark.putalpha(limb)
        shade.alpha_composite(dark)
        sdraw.ellipse(
            [diameter * 0.14, diameter * 0.08, diameter * 0.48, diameter * 0.36],
            fill=(255, 255, 255, 40),
        )
        shade.putalpha(Image.composite(shade.split()[3], Image.new("L", shade.size, 0), mask))
        frame.paste(shade, (int(cx - radius), int(cy - radius)), shade)
        draw = ImageDraw.Draw(frame, "RGBA")
        draw.ellipse(
            [cx - radius, cy - radius, cx + radius, cy + radius],
            outline=(110, 190, 255, 220), width=max(2, 3 * self.scale),
        )
        draw.ellipse(
            [cx - radius * 1.04, cy - radius * 1.04, cx + radius * 1.04, cy + radius * 1.04],
            outline=(80, 150, 255, 70), width=max(2, 8 * self.scale),
        )
        if self.cfg.title:
            font = load_font(int(54 * self.scale), self.cfg.font_path)
            self._centered_text(draw, self.cfg.title.upper(), self.h * 0.78, font,
                                (255, 255, 255), stroke=3 * self.scale)
        return frame

    def _map_scene(self, progress: float, time_s: float) -> Image.Image:
        cfg = self.cfg
        scene_t = phase_progress(progress, 0.45, 1.0)
        zoom_factor = lerp(1.0, 1.10, ease_in_out_cubic(scene_t))
        frame = self._draw_map_layer(zoom_factor)
        overlay = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay, "RGBA")

        # Highlight polygon fade-in.
        if len(self.highlight) >= 3:
            fade = ease_out_cubic(phase_progress(progress, 0.48, 0.62))
            if fade > 0:
                points = [
                    self._to_frame(nx, ny, zoom_factor)
                    for nx, ny in self.highlight
                ]
                alpha = int(cfg.highlight_alpha * fade)
                draw.polygon(points, fill=cfg.highlight_color + (alpha,))
                draw.line(
                    points + [points[0]],
                    fill=(255, 255, 255, int(230 * fade)),
                    width=max(2, 4 * self.scale),
                )

        # Pin drop + pulse.
        if cfg.pin:
            pin_t = phase_progress(progress, 0.55, 0.68)
            if pin_t > 0:
                px, py = self._to_frame(cfg.pin[0], cfg.pin[1], zoom_factor)
                drop = ease_out_back(pin_t)
                pin_y = py - (1.0 - drop) * self.h * 0.16
                pulse_t = (time_s % 1.6) / 1.6
                for ring in range(2):
                    rt = (pulse_t + ring * 0.5) % 1.0
                    r = (18 + rt * 74) * self.scale
                    draw.ellipse(
                        [px - r, py - r * 0.42, px + r, py + r * 0.42],
                        outline=cfg.accent_color + (int(190 * (1 - rt)),),
                        width=max(2, 4 * self.scale),
                    )
                r = 34 * self.scale
                draw.polygon(
                    [(px - r * 0.72, pin_y - r * 0.4), (px + r * 0.72, pin_y - r * 0.4),
                     (px, py)],
                    fill=(220, 38, 38, 255),
                )
                draw.ellipse(
                    [px - r, pin_y - r * 2.1, px + r, pin_y - r * 0.1],
                    fill=(220, 38, 38, 255), outline=(255, 255, 255, 255),
                    width=max(2, 4 * self.scale),
                )
                inner = r * 0.42
                cy = pin_y - r * 1.1
                draw.ellipse(
                    [px - inner, cy - inner, px + inner, cy + inner],
                    fill=(255, 255, 255, 255),
                )

        frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(frame, "RGBA")
        self._draw_badges(draw, progress)
        self._draw_info_card(draw, progress)
        self._draw_captions(draw, time_s)
        if cfg.center is not None and cfg.map_image is None:
            font = load_font(int(19 * self.scale), cfg.font_path)
            draw.text(
                (14 * self.scale, self.h - 30 * self.scale),
                ESRI_ATTRIBUTION, font=font, fill=(255, 255, 255, 200),
                stroke_width=2, stroke_fill=(0, 0, 0, 200),
            )
        return frame

    def _draw_badges(self, draw: ImageDraw.ImageDraw, progress: float) -> None:
        cfg = self.cfg
        fade = ease_out_cubic(phase_progress(progress, 0.45, 0.55))
        if fade <= 0:
            return
        font = load_font(int(30 * self.scale), cfg.font_path)
        y = 26 * self.scale
        if cfg.badge:
            self._pill(draw, cfg.badge.upper(), 24 * self.scale, y, font,
                       cfg.accent_color, (0, 0, 0), fade)
        if cfg.date_badge:
            bbox = draw.textbbox((0, 0), cfg.date_badge.upper(), font=font)
            width = bbox[2] - bbox[0] + 36 * self.scale
            self._pill(draw, cfg.date_badge.upper(), self.w - width - 24 * self.scale,
                       y, font, (200, 30, 30), (255, 255, 255), fade)

    def _pill(self, draw, text, x, y, font, bg, fg, fade) -> None:
        bbox = draw.textbbox((0, 0), text, font=font)
        pad_x, pad_y = 18 * self.scale, 9 * self.scale
        w = bbox[2] - bbox[0] + pad_x * 2
        h = bbox[3] - bbox[1] + pad_y * 2
        alpha = int(255 * fade)
        draw.rounded_rectangle(
            [x, y, x + w, y + h], radius=h // 2, fill=bg + (alpha,)
        )
        draw.text((x + pad_x - bbox[0], y + pad_y - bbox[1]), text,
                  font=font, fill=fg + (alpha,))

    def _draw_info_card(self, draw: ImageDraw.ImageDraw, progress: float) -> None:
        cfg = self.cfg
        if not cfg.heading and not cfg.info_line:
            return
        slide = ease_out_cubic(phase_progress(progress, 0.50, 0.64))
        if slide <= 0:
            return
        margin = 30 * self.scale
        card_w = self.w - margin * 2
        heading_font = load_font(int(46 * self.scale), cfg.font_path)
        info_font = load_font(int(33 * self.scale), cfg.font_path)
        heading_lines = self._wrap(draw, cfg.heading, heading_font, card_w - 48 * self.scale)
        info_lines = self._wrap(draw, cfg.info_line, info_font, card_w - 48 * self.scale)
        line_h_h = int(56 * self.scale)
        line_h_i = int(42 * self.scale)
        card_h = (
            30 * self.scale
            + len(heading_lines) * line_h_h
            + (10 * self.scale if heading_lines and info_lines else 0)
            + len(info_lines) * line_h_i
            + 26 * self.scale
        )
        top = lerp(-card_h - 20, 96 * self.scale, slide)
        draw.rounded_rectangle(
            [margin, top, margin + card_w, top + card_h],
            radius=24 * self.scale,
            fill=cfg.card_color + (232,),
            outline=cfg.accent_color + (255,),
            width=max(2, 3 * self.scale),
        )
        y = top + 28 * self.scale
        for line in heading_lines:
            draw.text((margin + 24 * self.scale, y), line,
                      font=heading_font, fill=cfg.accent_color + (255,))
            y += line_h_h
        if heading_lines and info_lines:
            y += 10 * self.scale
        for line in info_lines:
            draw.text((margin + 24 * self.scale, y), line,
                      font=info_font, fill=(255, 255, 255, 255))
            y += line_h_i

    def _draw_captions(self, draw: ImageDraw.ImageDraw, time_s: float) -> None:
        if not self.captions:
            return
        active = active_word_index(self.captions, time_s)
        if active is None:
            return
        line = line_for_word(self.caption_lines, active)
        font = load_font(int(58 * self.scale), self.cfg.font_path)
        words = [self.captions[i].word for i in line]
        gap = 16 * self.scale
        widths = [draw.textlength(word, font=font) for word in words]
        total = sum(widths) + gap * (len(words) - 1)
        # Shrink font if the line is too wide (leave room for the
        # highlight box padding and text outline on both sides).
        max_width = self.w - 64 * self.scale
        if total > max_width:
            ratio = max_width / total
            font = load_font(max(20, int(58 * self.scale * ratio)), self.cfg.font_path)
            widths = [draw.textlength(word, font=font) for word in words]
            total = sum(widths) + gap * (len(words) - 1)
        x = (self.w - total) / 2
        y = self.h * 0.80
        for index, word, width in zip(line, words, widths):
            if index == active:
                pad = 10 * self.scale
                draw.rounded_rectangle(
                    [x - pad, y - pad * 0.6, x + width + pad, y + 72 * self.scale],
                    radius=14 * self.scale,
                    fill=self.cfg.accent_color + (255,),
                )
                draw.text((x, y), word, font=font, fill=(0, 0, 0, 255))
            else:
                draw.text(
                    (x, y), word, font=font, fill=(255, 255, 255, 255),
                    stroke_width=max(2, 5 * self.scale),
                    stroke_fill=(0, 0, 0, 255),
                )
            x += width + gap

    @staticmethod
    def _wrap(draw, text: str, font, max_width: float) -> List[str]:
        if not text:
            return []
        lines: List[str] = []
        current = ""
        for word in text.split():
            trial = f"{current} {word}".strip()
            bbox = draw.textbbox((0, 0), trial, font=font)
            if bbox[2] - bbox[0] <= max_width or not current:
                current = trial
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    def _centered_text(self, draw, text, y, font, color, stroke=0) -> None:
        bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)
        x = (self.w - (bbox[2] - bbox[0])) / 2 - bbox[0]
        draw.text((x, y), text, font=font, fill=color + (255,),
                  stroke_width=stroke, stroke_fill=(0, 0, 0, 255))

    # -- public ----------------------------------------------------------
    def render_frame(self, time_s: float) -> Image.Image:
        """Render one frame at ``time_s`` seconds."""
        progress = clamp01(time_s / self.cfg.duration)
        if progress < 0.20:
            frame = self._globe_frame(progress)
        elif progress < 0.45:
            # Expanding circular reveal from globe to full map.
            globe = self._globe_frame(0.20)
            scene = self._map_scene(progress, time_s)
            t = ease_in_out_cubic(phase_progress(progress, 0.20, 0.45))
            radius = lerp(self.w * 0.42, self.h * 0.72, t)
            cx, cy = self.w / 2, self.h * 0.46
            mask = Image.new("L", (self.w, self.h), 0)
            ImageDraw.Draw(mask).ellipse(
                [cx - radius, cy - radius, cx + radius, cy + radius], fill=255
            )
            mask = mask.filter(ImageFilter.GaussianBlur(6 * self.scale))
            frame = Image.composite(scene, globe, mask)
        else:
            frame = self._map_scene(progress, time_s)
        if self.scale != 1:
            frame = frame.resize((self.cfg.width, self.cfg.height), Image.LANCZOS)
        return frame.convert("RGB")


# --------------------------------------------------------------------------
# Encoding
# --------------------------------------------------------------------------

def render_video(
    cfg: MapShortConfig,
    output: Path,
    frames_only_dir: Optional[Path] = None,
) -> Path:
    """Render the full animation to ``output`` (mp4) or PNG frames."""
    renderer = FrameRenderer(cfg, load_map_image(cfg))
    total_frames = max(1, round(cfg.duration * cfg.fps))
    if frames_only_dir is not None:
        frames_only_dir.mkdir(parents=True, exist_ok=True)
        for index in range(total_frames):
            frame = renderer.render_frame(index / cfg.fps)
            frame.save(frames_only_dir / f"frame_{index:05d}.png")
        return frames_only_dir
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{cfg.width}x{cfg.height}",
        "-r", str(cfg.fps),
        "-i", "-",
        "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-crf", "19", "-preset", "medium",
        "-movflags", "+faststart",
        str(output),
    ]
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    assert process.stdin is not None
    try:
        for index in range(total_frames):
            frame = renderer.render_frame(index / cfg.fps)
            process.stdin.write(frame.tobytes())
    finally:
        process.stdin.close()
    stderr = process.stderr.read().decode("utf-8", "replace") if process.stderr else ""
    if process.wait() != 0:
        raise RuntimeError(f"ffmpeg failed:\n{stderr[-2000:]}")
    return output


def example_config() -> dict:
    """The example config written by ``map-shorts-maker init``."""
    return {
        "title": "Map Shorts",
        "heading": "Neelum Valley",
        "info_line": "Sharda bridge rescue operation jaari hai",
        "badge": "Map Shorts",
        "date_badge": "Demo",
        "map_image": "sample_map.png",
        "highlight_polygon": [
            [0.30, 0.18], [0.58, 0.10], [0.74, 0.30], [0.68, 0.55],
            [0.52, 0.78], [0.36, 0.70], [0.26, 0.44],
        ],
        "pin": [0.52, 0.42],
        "caption_text": "Ruko ruko, ye jagah map par dekho. Rescue team yahan pohanch gayi hai.",
        "duration": 6,
        "fps": 30,
        "width": 720,
        "height": 1280,
        "highlight_color": "#008c46",
        "accent_color": "#ffd100",
    }
