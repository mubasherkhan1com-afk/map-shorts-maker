# Changelog

## 0.1.0 — 2027-01-01

First release.

- Globe intro (map texture clipped into a shaded sphere) with title.
- Expanding circular zoom transition into the full map scene.
- Highlight polygon (normalized points or GeoJSON) with fade-in.
- Location pin with drop bounce and pulse rings.
- Top info card (heading + line), channel/date badges.
- Word-by-word captions (timed words or auto-timed plain text),
  active word highlighted.
- Map sources: user-supplied image (offline) or Esri World Imagery
  tiles by center + zoom, with on-video attribution.
- CLI: `render` (mp4 via FFmpeg, or `--frames-only` PNGs) and `init`.
- Generated sample map + example config; 9 tests.
