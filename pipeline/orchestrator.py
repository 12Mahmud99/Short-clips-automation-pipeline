"""End-to-end TikTok clip pipeline."""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from .clipper import ClipJob, cut_clips
from .config import load_config

logger = logging.getLogger(__name__)


@dataclass
class PipelineResult:
    downloaded: str | None
    clips: list[ClipJob]


class Pipeline:
    def __init__(self, config_path: str | None = None) -> None:
        self.config = load_config(config_path)
        self.work_dir = Path(self.config.work_dir)
        self.download_dir = Path(self.config.download.output_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._ffprobe = shutil.which("ffprobe")
        self._ffmpeg = shutil.which("ffmpeg")
        if not self._ffprobe or not self._ffmpeg:
            raise RuntimeError("ffmpeg and ffprobe must be installed and on PATH")

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def run(self, source_url: str, clip_ranges: list[tuple[float, float]]) -> PipelineResult:
        """Download a YouTube video and cut it into TikTok-ready clips."""
        if Path(source_url).exists():
            downloaded = str(Path(source_url).resolve())
            logger.info("Using local file: %s", downloaded)
        else:
            downloaded = self.download(source_url)
        clips = self.clip(downloaded, clip_ranges)
        return PipelineResult(downloaded=downloaded, clips=clips)

    def download(self, source_url: str) -> str:
        from .downloader import download_video

        return download_video(source_url, self.download_dir, self.config.download)

    def clip(
        self, video_path: str, clip_ranges: list[tuple[float, float]]
    ) -> list[ClipJob]:
        return cut_clips(video_path, clip_ranges, self.config.clip, self.work_dir)

    # ------------------------------------------------------------------ #
    # Manifest
    # ------------------------------------------------------------------ #
    def write_manifest(self, result: PipelineResult) -> None:
        manifest = {
            "downloaded": result.downloaded,
            "clips": [
                {
                    "video_id": c.video_id,
                    "title": c.title,
                    "start": c.start,
                    "end": c.end,
                    "duration": c.duration,
                    "output_path": c.output_path,
                }
                for c in result.clips
            ],
        }
        manifest_path = Path(self.config.manifest_path)
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2))
        logger.info("Wrote manifest to %s", manifest_path)


def default_cli() -> int:
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    parser = argparse.ArgumentParser(description="TikTok clip automation pipeline")
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument(
        "--ranges",
        help="Clip ranges as 'start:end,start:end' (seconds)",
        required=True,
    )
    parser.add_argument("--config", help="JSON config path")
    args = parser.parse_args()

    ranges = []
    for item in args.ranges.split(","):
        start, end = item.split(":")
        ranges.append((float(start), float(end)))

    pipeline = Pipeline(args.config)
    result = pipeline.run(args.url, ranges)
    pipeline.write_manifest(result)

    print(f"Downloaded: {result.downloaded}")
    for c in result.clips:
        print(f"Clip: {c.output_path} ({c.start}s-{c.end}s, {c.duration:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(default_cli())
