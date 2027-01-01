# map-shorts-maker

![map-shorts-maker — globe to satellite map zoom for vertical shorts](docs/social-preview.png)

**Map wali news video ek JSON config se — globe se satellite map tak zoom, highlight, pin aur word-by-word captions.**

`map-shorts-maker` renders vertical **720×1280 map-animation shorts** in the
style of map-news channels: the video opens on a round globe, zooms through
an expanding circular reveal into a satellite-style map, fades in a
highlighted region, drops a pulsing location pin, slides in a top info
card, and plays big word-by-word captions with the active word highlighted.

Everything is drawn frame-by-frame with **Pillow** and encoded with
**FFmpeg**. No API keys, no account, no browser automation. Bring your own
map image and it works fully offline; or give a center lat/lon + zoom and
it fetches Esri World Imagery tiles for you.

## Features

- **Globe intro** — map texture clipped into a shaded sphere with an
  atmosphere rim, slow rotation pan and channel title.
- **Zoom transition** — expanding circular reveal from globe to full map,
  then a gentle Ken Burns drift toward the pin.
- **Region highlight** — polygon from normalized points or a GeoJSON file,
  any color/alpha, white outline, fade-in.
- **Location pin** — drop bounce, pulse rings, stays anchored to the map
  while it zooms.
- **Info card + badges** — heading and info line in a slide-in card,
  channel badge and date badge in the corners.
- **Word-by-word captions** — timed words from your TTS/transcription, or
  plain text auto-timed across the video; active word in a yellow box,
  auto-shrinking to fit the frame.
- **Two map sources** — your own image (offline, any style) or Esri World
  Imagery tiles by `center` + `zoom` (attribution drawn automatically).
- **Config-driven** — one JSON file per video; colors, duration, fps,
  resolution, font and supersampling included.

## Install

Requires Python 3.9+, Pillow, and FFmpeg on your PATH.

```bash
git clone https://github.com/mubasherkhan1com-afk/map-shorts-maker.git
cd map-shorts-maker
pip install .
```

## Quickstart

```bash
# Write an example config + generated sample map (works offline)
map-shorts-maker init

# Render it
map-shorts-maker render config.json -o map-short.mp4
```

Or render the bundled example directly:

```bash
python -m map_shorts_maker render examples/config.json -o demo.mp4
```

Use `--frames-only frames/` to get PNG frames instead of an mp4 (handy for
debugging or feeding another editor).

## Config reference

| Key | Type | Default | Meaning |
|---|---|---|---|
| `title` | string | `"Map Short"` | Title shown under the globe |
| `heading` | string | `""` | Info-card heading (accent color) |
| `info_line` | string | `""` | Info-card second line (wraps) |
| `badge` | string | `""` | Top-left pill, e.g. channel name |
| `date_badge` | string | `""` | Top-right red pill, e.g. date |
| `map_image` | string | — | Path to your map image (relative to config) |
| `center` | `[lat, lon]` | — | Fetch satellite tiles around this point |
| `zoom` | int | `6` | Tile zoom level (higher = closer) |
| `tile_grid` | int | `3` | Fetch `tile_grid × tile_grid` tiles |
| `highlight_polygon` | `[[x, y], …]` | `[]` | Normalized 0..1 points over the map |
| `highlight_geojson` | string | — | GeoJSON Polygon file (alternative) |
| `geojson_bounds` | `[w, s, e, n]` | ring bounds | Lon/lat bounds the GeoJSON maps onto |
| `pin` | `[x, y]` | — | Normalized pin position over the map |
| `caption_words` | list | — | `[{"word", "start", "end"}]` in seconds |
| `caption_text` | string | `""` | Plain text, auto-timed after the intro |
| `duration` | float | `8` | Video length in seconds |
| `fps` | int | `30` | Frames per second |
| `width` / `height` | int | `720` / `1280` | Output resolution |
| `highlight_color` | `#RRGGBB` | `#008c46` | Highlight fill color |
| `highlight_alpha` | int | `150` | Highlight opacity 0–255 |
| `accent_color` | `#RRGGBB` | `#ffd100` | Badges, card border, active word |
| `card_color` | `#RRGGBB` | `#0a1220` | Info-card background |
| `font_path` | string | system bold | Path to a `.ttf` font |
| `supersample` | `1` or `2` | `1` | Render at 2× and downscale (sharper) |

Exactly one of `map_image` or `center` is required. With fetched tiles,
`pin` and `highlight_polygon` are normalized over the tile mosaic (the
center of the mosaic is your `center` point).

### Example: real satellite tiles

```json
{
  "title": "Map Shorts",
  "heading": "Lahore",
  "info_line": "Smog ki wajah se motorway band",
  "badge": "Map Shorts",
  "date_badge": "1 Jan 2027",
  "center": [31.55, 74.34],
  "zoom": 9,
  "pin": [0.5, 0.5],
  "caption_text": "Lahore mein aaj smog bohat zyada hai, motorway band kar di gayi hai.",
  "duration": 8
}
```

## How it works

The timeline is split into phases of the total duration:

| Phase | What happens |
|---|---|
| 0–20% | Globe intro: shaded sphere, rotating texture, title |
| 20–45% | Expanding circular reveal into the map |
| 45–100% | Map scene: highlight fade-in (48%), info card slide-in (50%), pin drop + pulse (55%), captions, slow zoom toward the pin |

Frames are rendered with Pillow (easing functions for every motion) and
piped as rawvideo into FFmpeg/libx264, so there are no intermediate files
and no quality loss from re-encoding stills.

## Tile attribution

When `center` is used, imagery comes from **Esri World Imagery**
(Esri, Maxar, Earthstar Geographics). The tool draws the attribution line
on the video automatically — please keep it there, and check Esri's terms
for your use case. If you supply your own `map_image`, attribution is
your responsibility.

## Limitations

- This is a **2D renderer**: the globe is a shaded circle with a panning
  texture, not a real 3D sphere, and the "zoom" is a reveal + scale, not
  a continuous 3D camera flight. It reads well at short-form sizes, but
  it is not Google Earth.
- Highlight/pin coordinates are normalized over the map image/mosaic;
  there is no built-in country-boundary database. GeoJSON support expects
  you to provide the polygon and its bounds.
- No audio: add voiceover/music in your editor, or mux with FFmpeg.
  Caption timings can come from your TTS/transcription word timestamps.
- Rendering is CPU-bound Pillow: roughly real-time to a few× slower
  depending on machine and supersampling.

## Roadmap

- [ ] Built-in country polygons (Natural Earth) by ISO code
- [ ] Route/line animation between two pins
- [ ] Flag-fill highlight (clip a flag image into the polygon)
- [ ] Optional voiceover muxing + caption timing from SRT
- [ ] Multiple scenes (cut between regions) in one config

## Contributing

Issues and pull requests are welcome — especially sample configs for real
regions, font suggestions for Urdu/Hindi script, and performance fixes.
Please add a test for new behavior (`python -m pytest tests/`).

## License

[MIT](LICENSE) © 2027 Mubasher Khan
