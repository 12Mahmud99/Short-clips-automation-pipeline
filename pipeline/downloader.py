"""YouTube video downloader using yt-dlp."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from .config import DownloadConfig

logger = logging.getLogger(__name__)


def _yt_dlp_available() -> bool:
    try:
        import yt_dlp  # noqa: F401  # type: ignore[import-untyped]

        return True
    except ImportError:
        return False

def download_video(source_url: str, output_dir: Path, config: DownloadConfig) -> str:
    """Download a YouTube video and return the path to the downloaded file."""
    output_dir.mkdir(parents=True, exist_ok=True)

    if not _yt_dlp_available():
        raise RuntimeError(
            "yt-dlp is not installed. Install it with: pip install yt-dlp"
        )

    output_template = str(output_dir / "%(id)s.%(ext)s")
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "-f",
        config.format,
        "-o",
        output_template,
        "--no-playlist",
        "--retries",
        "3",
        "--fragment-retries",
        "3",
        source_url,
    ]
    if config.write_info_json:
        cmd.insert(-1, "--write-info-json")
    if config.write_thumbnail:
        cmd.insert(-1, "--write-thumbnail")

    logger.info("Downloading %s", source_url)
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp failed: {result.stderr}")

    # Find the downloaded video file (exclude info json / thumbnails)
    candidates = [
        p
        for p in output_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}
    ]
    if not candidates:
        raise FileNotFoundError("No video file found after download")

    # Prefer the most recently modified file
    video_path = max(candidates, key=lambda p: p.stat().st_mtime)
    logger.info("Downloaded to %s", video_path)
    return str(video_path)
