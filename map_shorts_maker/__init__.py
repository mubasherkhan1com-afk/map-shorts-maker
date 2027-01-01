"""map-shorts-maker: vertical map-animation shorts from a JSON config."""

from .captions import CaptionWord, auto_time_captions
from .geo import latlon_to_tile, latlon_to_world_pixel
from .render import FrameRenderer, MapShortConfig, make_sample_map, render_video

__version__ = "0.1.0"

__all__ = [
    "CaptionWord",
    "FrameRenderer",
    "MapShortConfig",
    "__version__",
    "auto_time_captions",
    "latlon_to_tile",
    "latlon_to_world_pixel",
    "make_sample_map",
    "render_video",
]
