"""Clip extraction: cut YouTube downloads into TikTok-ready vertical clips."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from .config import ClipConfig, PlatformConfig, get_platform_config
from .hashtag_generator import generate_hashtags

logger = logging.getLogger(__name__)


class VideoInfo(NamedTuple):
    duration: float
    width: int
    height: int


@dataclass
class ClipJob:
    source_url: str
    video_id: str
    title: str
    start: float
    end: float
    duration: float
    output_path: str
    platform: str = "tiktok"
    description: str = ""


def probe(video_path: str) -> VideoInfo:
    """Return duration, width, height for a video file using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_entries",
        "format=duration",
        video_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    import json

    data = json.loads(result.stdout)
    video_streams = [
        s for s in data.get("streams", []) if s.get("codec_type") == "video"
    ]
    if not video_streams:
        raise RuntimeError(f"No video stream found in {video_path}")
    stream = video_streams[0]
    width = int(stream["width"])
    height = int(stream["height"])
    duration = float(data["format"]["duration"])
    return VideoInfo(duration=duration, width=width, height=height)


def _validate_range(
    start: float, end: float, platform_config: PlatformConfig
) -> None:
    if start < 0:
        raise ValueError(f"start must be >= 0, got {start}")
    if end <= start:
        raise ValueError(f"end ({end}) must be > start ({start})")
    duration = end - start
    if duration < platform_config.min_duration:
        raise ValueError(
            f"clip duration {duration:.1f}s is below minimum "
            f"{platform_config.min_duration}s for {platform_config.name}"
        )
    if duration > platform_config.max_duration:
        raise ValueError(
            f"clip duration {duration:.1f}s exceeds maximum "
            f"{platform_config.max_duration}s for {platform_config.name}"
        )


def _scale_filter(info: VideoInfo, platform_config: PlatformConfig) -> str:
    """Build ffmpeg -vf filter to fit video into platform dimensions."""
    if platform_config.pad_to_fit:
        # Scale down to fit inside the frame, pad with blurred background.
        return (
            f"split=2[bg][fg];"
            f"[bg]scale={platform_config.width}:{platform_config.height}:"
            f"force_original_aspect_ratio=increase,"
            f"crop={platform_config.width}:{platform_config.height},"
            f"gblur=sigma=20[bg];"
            f"[fg]scale={platform_config.width}:{platform_config.height}:"
            f"force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2"
        )
    # Crop to fill: scale up to cover, then center-crop to exact size.
    return (
        f"scale={platform_config.width}:{platform_config.height}:"
        f"force_original_aspect_ratio=increase,"
        f"crop={platform_config.width}:{platform_config.height}"
    )


def generate_description(title: str, hashtags: list[str]) -> str:
    """Generate a TikTok caption from the video title and hashtags."""
    title = title.strip()
    tags = " ".join(hashtags)
    return f"{title} {tags}".strip()


def _generate_clip_description(
    title: str,
    clip_config: ClipConfig,
    platform_config: PlatformConfig,
    video_path: str = "",
) -> str:
    """Generate a TikTok caption from title and hashtags (static/dynamic/hybrid)."""
    mode = clip_config.hashtags_mode
    platform_hashtags = list(platform_config.default_hashtags)

    if mode == "static":
        hashtags = platform_hashtags
    elif mode == "dynamic" and video_path:
        hashtags = generate_hashtags(
            video_path, platform=platform_config.name, num_hashtags=8
        )
    else:  # hybrid (default)
        dynamic = (
            generate_hashtags(
                video_path, platform=platform_config.name, num_hashtags=6
            )
            if video_path
            else []
        )
        hashtags = platform_hashtags + [
            h for h in dynamic if h not in platform_hashtags
        ]

    return generate_description(title, hashtags[:10])


def cut_clips(
    video_path: str,
    clip_ranges: list[tuple[float, float]],
    clip_config: ClipConfig,
    work_dir: Path,
    platform_config: PlatformConfig | None = None,
    source_url: str = "",
    title: str = "",
) -> list[ClipJob]:
    """Cut `video_path` into vertical clips for each (start, end) range."""
    if platform_config is None:
        platform_config = get_platform_config("tiktok")
    info = probe(video_path)
    work_dir = Path(work_dir)
    clips_dir = work_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    source = Path(video_path)
    video_id = source.stem
    display_title = title or source.stem
    platform = platform_config.name

    vf = _scale_filter(info, platform_config)
    jobs: list[ClipJob] = []

    for index, (start, end) in enumerate(clip_ranges, start=1):
        _validate_range(start, end, platform_config)
        if end > info.duration:
            raise ValueError(
                f"clip end {end}s exceeds video duration {info.duration:.1f}s"
            )

        output_path = str(clips_dir / f"{video_id}_clip{index:02d}.mp4")
        duration = end - start

        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{start:.3f}",
            "-i",
            video_path,
            "-t",
            f"{duration:.3f}",
            "-map",
            "0:v:0?",
            "-map",
            "0:a:0?",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-crf",
            str(clip_config.crf),
            "-preset",
            clip_config.preset,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            clip_config.audio_bitrate,
            "-movflags",
            "+faststart",
            output_path,
        ]
        logger.info(
            "Cutting clip %d/%d: %.1f-%.1f s -> %s",
            index,
            len(clip_ranges),
            start,
            end,
            output_path,
        )
        result = subprocess.run(cmd, check=False, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed for clip {index}: {result.stderr}")

        jobs.append(
            ClipJob(
                source_url=source_url,
                video_id=video_id,
                title=display_title,
                start=start,
                end=end,
                duration=duration,
                output_path=output_path,
                platform=platform,
                description=_generate_clip_description(
                    display_title,
                    clip_config,
                    platform_config,
                    video_path=video_path,
                ),
            )
        )

    return jobs
