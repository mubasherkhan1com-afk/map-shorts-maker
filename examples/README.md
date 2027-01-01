# Examples

`config.json` + `sample_map.png` render a 6-second demo short fully
offline (the sample map is generated, not real satellite imagery):

```bash
python -m map_shorts_maker render examples/config.json -o demo.mp4
```

To use real satellite imagery instead, replace `map_image` in the config
with a center and zoom — tiles are fetched from Esri World Imagery
(no API key; attribution is drawn on the video automatically):

```json
{
  "title": "Map Shorts",
  "heading": "Lahore",
  "info_line": "Smog ki wajah se motorway band",
  "center": [31.55, 74.34],
  "zoom": 9,
  "pin": [0.5, 0.5],
  "caption_text": "Lahore mein aaj smog bohat zyada hai.",
  "duration": 8
}
```

Note: with fetched tiles, `pin` and `highlight_polygon` are normalized
coordinates over the fetched tile mosaic (center tile = middle), not
lat/lon. See the main README's config reference.
