"""Command-line interface for map-shorts-maker."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .render import MapShortConfig, example_config, make_sample_map, render_video


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="map-shorts-maker",
        description=(
            "Make vertical map-animation shorts: globe intro, zoom into a "
            "satellite-style map, highlight, pin, info card and "
            "word-by-word captions. No API keys."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="render a video from a JSON config")
    render.add_argument("config", help="path to config JSON")
    render.add_argument("-o", "--output", default="map-short.mp4",
                        help="output mp4 path (default: map-short.mp4)")
    render.add_argument("--frames-only", metavar="DIR",
                        help="write PNG frames to DIR instead of encoding mp4")

    init = sub.add_parser("init", help="write an example config + sample map")
    init.add_argument("--dir", default=".",
                      help="directory to write config.json and sample_map.png")
    return parser


def cmd_init(directory: Path) -> int:
    directory.mkdir(parents=True, exist_ok=True)
    config_path = directory / "config.json"
    map_path = directory / "sample_map.png"
    config_path.write_text(
        json.dumps(example_config(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    make_sample_map().save(map_path)
    print(f"Wrote {config_path}")
    print(f"Wrote {map_path}")
    print(f"Now run: map-shorts-maker render {config_path} -o map-short.mp4")
    return 0


def cmd_render(config_path: Path, output: Path, frames_only) -> int:
    cfg = MapShortConfig.from_file(config_path)
    if frames_only:
        result = render_video(cfg, output, frames_only_dir=Path(frames_only))
        print(f"Frames written to {result}")
    else:
        result = render_video(cfg, output)
        print(f"Video written to {result} "
              f"({cfg.width}x{cfg.height}, {cfg.duration}s @ {cfg.fps}fps)")
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            return cmd_init(Path(args.dir))
        if args.command == "render":
            return cmd_render(Path(args.config), Path(args.output), args.frames_only)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
